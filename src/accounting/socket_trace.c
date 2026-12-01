/* BCC program: count completed TCP/UDP socket payload operations, not wire traffic. */
#include <uapi/linux/ptrace.h>
#include <linux/sched.h>
#include <linux/net.h>
#include <net/sock.h>

/** Lifetime identity of a process in the initial PID namespace. */
struct payload_identity {
    u64 start_ns;
    u32 pid;
};

/** One matched invocation, including the direction of its operation. */
struct payload_pending_call {
    struct payload_identity process;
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

/** Qualify a socket operation and capture its executing process lifetime. */
static __always_inline int enter(struct socket *socket, u32 receive, int flags)
{
    u64 thread = bpf_get_current_pid_tgid();
    if ((u32)bpf_get_current_uid_gid() != TARGET_UID) {
        return 0;
    }
    pending.delete(&thread);
    if (receive && (flags & MSG_PEEK)) {
        return 0;
    }
    struct task_struct *task = (struct task_struct *)bpf_get_current_task();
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
    call.process.start_ns = task->group_leader->start_boottime;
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
int trace_return(struct pt_regs *context)
{
    u64 thread = bpf_get_current_pid_tgid();
    struct payload_pending_call *call = pending.lookup(&thread);
    if (!call) {
        return 0;
    }
    long amount = PT_REGS_RC(context);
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
