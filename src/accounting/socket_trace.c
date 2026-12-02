/* BCC program: count completed TCP/UDP socket payload operations, not wire traffic. */
#include <uapi/linux/ptrace.h>
#include <linux/sched.h>
#include <linux/cred.h>
#include <linux/net.h>
#include <net/sock.h>

/** Lifetime identity of a process in the initial PID namespace. */
struct payload_identity {
    u64 start_ns;
    u32 pid;
    u32 uid;
};

/** One matched invocation, including the direction of its operation. */
struct payload_pending_call {
    struct payload_identity process;
    u64 credential;
    u64 entered_ns;
    u32 receive;
};

/** Cumulative observed bytes, never packet contents. */
struct payload_counters {
    u64 received;
    u64 sent;
};

BPF_HASH(pending, u64, struct payload_pending_call, 16384);
BPF_HASH(totals, struct payload_identity, struct payload_counters, 16384);
BPF_ARRAY(loss, u64, 1);

/** Record map exhaustion so userspace can invalidate the provider generation. */
static __always_inline void mark_loss(void)
{
    u32 index = 0;
    u64 *count = loss.lookup(&index);
    if (count) {
        __sync_fetch_and_add(count, 1);
    }
}

/** Check all user identities against the operation's recorded UID. */
static __always_inline int matching_credentials(struct task_struct *task, u32 uid)
{
    return task->cred->uid.val == uid && task->cred->euid.val == uid &&
           task->cred->suid.val == uid && task->cred->fsuid.val == uid &&
           task->real_cred->uid.val == uid && task->real_cred->euid.val == uid &&
           task->real_cred->suid.val == uid && task->real_cred->fsuid.val == uid;
}

/** Qualify a socket operation and capture its executing process lifetime. */
static __always_inline int enter(struct socket *socket, u32 receive, int flags)
{
    u64 thread = bpf_get_current_pid_tgid();
    u32 uid = (u32)bpf_get_current_uid_gid();
    if (pending.lookup(&thread)) {
        mark_loss();
        pending.delete(&thread);
    }
#ifndef ALL_UIDS
    if (uid != TARGET_UID) {
        return 0;
    }
#endif
    if (receive && (flags & MSG_PEEK)) {
        return 0;
    }
    struct task_struct *task = (struct task_struct *)bpf_get_current_task();
    /* Do not expose privileged or mixed-credential operations to ordinary UIDs. */
    if (!matching_credentials(task, uid)) {
        return 0;
    }
    if (task->flags & (PF_KTHREAD | PF_IO_WORKER)) {
        return 0;
    }
    struct sock *sk = socket->sk;
    if (!sk) {
        return 0;
    }
    u16 family = sk->__sk_common.skc_family;
    u16 protocol = sk->sk_protocol;
    if ((family != AF_INET && family != AF_INET6) ||
        (protocol != IPPROTO_TCP && protocol != IPPROTO_UDP)) {
        return 0;
    }
    struct payload_pending_call call = {};
    call.process.pid = thread >> 32;
    call.process.uid = uid;
    call.process.start_ns = task->group_leader->start_boottime;
    call.credential = (u64)task->cred;
    call.entered_ns = bpf_ktime_get_ns();
    call.receive = receive;
    if (pending.update(&thread, &call) < 0) {
        mark_loss();
    }
    return 0;
}

/** Attach to the generic send entry point, avoiding IPv4/IPv6 nested double counting. */
int trace_send(struct pt_regs *context, struct socket *socket)
{
    return enter(socket, 0, 0);
}

/** Attach to the generic receive entry point, excluding nonconsuming peeks. */
int trace_receive(struct pt_regs *context, struct socket *socket,
                  struct msghdr *message, int flags)
{
    return enter(socket, 1, flags);
}

/** Count successful returned payload lengths and discard failed calls. */
static __always_inline int finish(struct pt_regs *context, u32 receive)
{
    u64 thread = bpf_get_current_pid_tgid();
    struct payload_pending_call *call = pending.lookup(&thread);
    if (!call) {
        return 0;
    }
    long amount = PT_REGS_RC(context);
    struct task_struct *task = (struct task_struct *)bpf_get_current_task();
    if (call->receive != receive ||
        (u32)bpf_get_current_uid_gid() != call->process.uid ||
        !matching_credentials(task, call->process.uid) ||
        (u64)task->cred != call->credential ||
        task->group_leader->start_boottime != call->process.start_ns) {
        mark_loss();
        pending.delete(&thread);
        return 0;
    }
    if (amount > 0) {
        struct payload_counters zero = {};
        struct payload_counters *total = totals.lookup_or_try_init(&call->process, &zero);
        if (!total) {
            mark_loss();
        } else if (call->receive) {
            __sync_fetch_and_add(&total->received, amount);
        } else {
            __sync_fetch_and_add(&total->sent, amount);
        }
    }
    pending.delete(&thread);
    return 0;
}

/** Match only a send invocation to its corresponding return. */
int trace_send_return(struct pt_regs *context)
{
    return finish(context, 0);
}

/** Match only a receive invocation to its corresponding return. */
int trace_receive_return(struct pt_regs *context)
{
    return finish(context, 1);
}

/** Discard unmatched invocations when their owning thread exits. */
TRACEPOINT_PROBE(sched, sched_process_exit)
{
    u64 thread = bpf_get_current_pid_tgid();
    if (pending.lookup(&thread)) {
        mark_loss();
        pending.delete(&thread);
    }
    return 0;
}
