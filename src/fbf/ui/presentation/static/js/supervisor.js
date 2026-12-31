// Warns, on any page, when a run should advance and fbf-api has no supervisor.
const watchSupervisor = (() => {
    const CHECK_MS = 5000;
    const MESSAGE = 'No supervisor is running, so no study advances. Start it with: fbf-api work';
    let waiting = false;
    let checkedAt = -Infinity;

    // Writing the same text again would announce it again.
    function write(text) {
        const warning = document.getElementById('supervisor-warning');
        if (warning.textContent !== text) warning.textContent = text;
    }

    // Each page calls it with the runs that it has just shown.
    return async runs => {
        waiting = runs.some(run => run.state === 'queued' || run.state === 'running');
        if (!waiting) {
            write('');
            return;
        }
        if (performance.now() - checkedAt < CHECK_MS) return;
        checkedAt = performance.now();
        let running = null;
        try {
            const response = await fetch('/api/v1/supervisor');
            if (response.ok) running = (await response.json()).running;
        } catch (error) {
            // The page itself says that the service does not answer.
        }
        write(waiting && running === false ? MESSAGE : '');
    };
})();
