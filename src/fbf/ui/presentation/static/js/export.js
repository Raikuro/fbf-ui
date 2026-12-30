// Export of the package of a run, and of each chart as an image or as its figures (D016).
window.FbfExport = (function () {
    'use strict';

    const FONT = 'px system-ui, sans-serif';

    function showError(box, message) {
        box.textContent = message;
        box.style.display = message ? 'block' : 'none';
    }

    function errorMessage(text, fallback) {
        try {
            return JSON.parse(text).detail.error.message || fallback;
        } catch (error) {
            return fallback;
        }
    }

    async function fetchRun(runId) {
        let response;
        try {
            response = await fetch('/api/v1/runs/' + encodeURIComponent(runId));
        } catch (error) {
            throw new Error('The UI server does not answer.');
        }
        if (response.ok) return response.json();
        throw new Error(errorMessage(await response.text(), 'The run could not be read.'));
    }

    // Do the work with the buttons disabled. A disabled button loses the focus.
    async function withButtons(buttons, clicked, errorBox, work) {
        buttons.forEach(button => { button.disabled = true; });
        showError(errorBox, '');
        try {
            await work();
        } catch (error) {
            showError(errorBox, error && error.message ? error.message : 'The export failed.');
        } finally {
            buttons.forEach(button => { button.disabled = false; });
            if (document.activeElement === document.body) clicked.focus();
        }
    }

    // The frame loads only if the answer is not a file: then it is an error, and the page stays.
    function download(url, errorBox) {
        const frame = document.createElement('iframe');
        frame.hidden = true;
        frame.src = url;
        frame.addEventListener('load', () => {
            const text = frame.contentDocument ? frame.contentDocument.body.textContent : '';
            showError(errorBox, errorMessage(text, 'The package could not be exported.'));
            frame.remove();
        });
        document.body.append(frame);
    }

    function packageButton(button, errorBox, runId) {
        button.addEventListener('click', () => withButtons([button], button, errorBox, async () => {
            // The errors that can be known before are shown here. The browser writes the file by itself.
            const run = await fetchRun(runId);
            if (run.state !== 'completed') {
                throw new Error('Only a completed run can be exported. This one is ' + run.state + '.');
            }
            download('/api/v1/runs/' + encodeURIComponent(runId) + '/package', errorBox);
        }));
    }

    function identify(item, run) {
        return {
            run: run.uuid,
            configuration_index: item.configuration,
            study_name: run.study_name,
            core_version: run.core_version,
            ui_version: document.body.dataset.uiVersion,
            definition_hash: run.definition_hash,
            data_hash: run.data_hash,
        };
    }

    function csvLine(values) {
        return values.map(value => {
            const text = value === null || value === undefined ? '' : String(value);
            return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
        }).join(',') + '\n';
    }

    function csvBlob(data, identities) {
        const lines = [csvLine(data.columns.concat(Object.keys(identities[0])))];
        data.rows.forEach(row => {
            const position = data.runs.length > 1
                ? data.runs.findIndex(item => item.label === row[0]) : 0;
            lines.push(csvLine(row.concat(Object.values(identities[position]))));
        });
        return new Blob(lines, { type: 'text/csv;charset=utf-8' });
    }

    function wrapText(context, text, width) {
        const lines = [];
        let line = '';
        const fits = candidate => context.measureText(candidate).width <= width;
        String(text).split(/\s+/).forEach(word => {
            if (fits(line ? line + ' ' + word : word)) {
                line = line ? line + ' ' + word : word;
                return;
            }
            if (line) lines.push(line);
            line = '';
            for (const character of word) {
                if (line && !fits(line + character)) {
                    lines.push(line);
                    line = '';
                }
                line += character;
            }
        });
        return line ? lines.concat(line) : lines;
    }

    function pngBlob(data, title, image, card, scale, identities) {
        const canvas = document.createElement('canvas');
        const context = canvas.getContext('2d');
        const margin = 12 * scale;
        const titleFont = '600 ' + 16 * scale + FONT;
        const footerFont = 10 * scale + FONT;
        const width = image.width - 2 * margin;

        context.font = titleFont;
        const titleLines = wrapText(context, title, width);
        context.font = footerFont;
        const shown = Object.entries(data.details)
            .map(([name, value]) => name + ': ' + value).join(' | ');
        const footerLines = wrapText(context, shown, width).concat(identities.flatMap((identity, position) => {
            const item = data.runs[position];
            return [
                (item.label ? item.label + ': ' : '') + identity.study_name,
                'Run ' + identity.run
                    + (item.configuration === null ? '' : ', configuration ' + item.configuration),
                'Core ' + identity.core_version + ', UI ' + identity.ui_version,
                'Study hash ' + identity.definition_hash,
                'Data hash ' + identity.data_hash,
            ].flatMap(text => wrapText(context, text, width));
        }));

        const titleHeight = titleLines.length * 20 * scale + margin;
        const footerHeight = footerLines.length * 13 * scale + margin;
        canvas.width = image.width;
        canvas.height = titleHeight + image.height + footerHeight + 2 * margin;
        context.fillStyle = getComputedStyle(card).backgroundColor;
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.fillStyle = getComputedStyle(card).color;
        context.textBaseline = 'top';
        context.font = titleFont;
        titleLines.forEach((line, index) => {
            context.fillText(line, margin, margin + index * 20 * scale);
        });
        context.drawImage(image, 0, margin + titleHeight);
        context.font = footerFont;
        const footerTop = titleHeight + image.height + 2 * margin;
        footerLines.forEach((line, index) => {
            context.fillText(line, margin, footerTop + index * 13 * scale);
        });
        return new Promise((resolve, reject) => {
            canvas.toBlob(blob => {
                if (blob) resolve(blob);
                else reject(new Error('The browser could not create the image.'));
            }, 'image/png');
        });
    }

    function save(blob, data, extension) {
        const runs = data.runs.map(item => item.run.substring(0, 8)
            + (item.configuration === null ? '' : '_c' + item.configuration));
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = [data.name, ...runs].join('_') + '.' + extension;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }

    // `read` returns what the chart shows now, or null:
    // {chart, name, details, columns, rows, runs: [{run, configuration, label}]}.
    // The details are what the page has selected, by name. The image has no other place that says it.
    // With several runs, the first column of each row is the label of its run.
    function chartButtons(canvas, read) {
        const container = canvas.parentElement;
        const card = canvas.closest('.card');
        const title = card.querySelector('.card-title').textContent;
        const actions = document.createElement('div');
        actions.className = 'export-actions';
        const errorBox = document.createElement('div');
        errorBox.className = 'error-box';
        errorBox.setAttribute('role', 'alert');
        errorBox.style.display = 'none';

        const buttons = [['png', 'Save image (PNG)'], ['csv', 'Save figures (CSV)']].map(([kind, text]) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'swr-button swr-button-secondary';
            button.textContent = text;
            button.setAttribute('aria-label', text + ': ' + title);
            button.addEventListener('click', () => withButtons(buttons, button, errorBox, async () => {
                // Before any wait, because the selection can change meanwhile.
                const data = read();
                if (!data) throw new Error('There is no chart to save.');
                const image = document.createElement('canvas');
                const scale = data.chart.currentDevicePixelRatio;
                if (kind === 'png') {
                    data.chart.stop();
                    data.chart.update('none');
                    image.width = canvas.width;
                    image.height = canvas.height;
                    image.getContext('2d').drawImage(canvas, 0, 0);
                }
                const ids = [...new Set(data.runs.map(item => item.run))];
                const runs = new Map(await Promise.all(ids.map(async id => [id, await fetchRun(id)])));
                const identities = data.runs.map(item => identify(item, runs.get(item.run)));
                const blob = kind === 'png'
                    ? await pngBlob(data, title, image, card, scale, identities)
                    : csvBlob(data, identities);
                save(blob, data, kind);
            }));
            return button;
        });
        actions.append(...buttons, errorBox);
        container.after(actions);

        // It also sees when a parent is hidden.
        const follow = () => {
            actions.style.display = container.getClientRects().length ? 'flex' : 'none';
        };
        new ResizeObserver(follow).observe(container);
        follow();
    }

    return { packageButton, chartButtons };
})();
