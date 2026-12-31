// Warns, on any page, while a run should advance and fbf-api has no supervisor.
const watchSupervisor = (() => {
    const CHECK_MS = 5000;
    const MESSAGE = 'No supervisor is running, so no study advances. Start it with: fbf-api work';
    let waiting = false;
    let checking = false;
    let timer = null;

    // Writing the same text again would announce it again.
    function write(text) {
        const warning = document.getElementById('supervisor-warning');
        if (warning.textContent !== text) warning.textContent = text;
    }

    // Only one question at a time, so an old answer never replaces a newer one.
    async function check() {
        timer = null;
        checking = true;
        let running = null;
        try {
            const response = await fetch('/api/v1/supervisor');
            if (response.ok) running = (await response.json()).running;
        } catch (error) {
            // The page itself says that the service does not answer.
        }
        checking = false;
        if (!waiting) return;
        write(running === false ? MESSAGE : '');
        timer = setTimeout(check, CHECK_MS);
    }

    // Each page calls it with the runs that it shows, and with none when it stops showing them.
    return runs => {
        waiting = runs.some(run => run.state === 'queued' || run.state === 'running');
        if (!waiting) {
            clearTimeout(timer);
            timer = null;
            write('');
        } else if (timer === null && !checking) {
            check();
        }
    };
})();
