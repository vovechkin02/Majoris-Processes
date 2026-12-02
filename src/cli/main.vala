/** Dispatches a headless observation without initializing GTK or a display. */
int main (string[] args) {
    return new Processes.SnapshotCommand ().run (args);
}
