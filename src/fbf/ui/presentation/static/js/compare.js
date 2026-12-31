const CHOSEN = document.getElementById('compare-chosen');
const CHOSEN_LOADING = document.getElementById('compare-chosen-loading');
const EMPTY = document.getElementById('compare-empty');
const NO_RUNS = document.getElementById('compare-no-runs');
const ADDRESS_NOTICE = document.getElementById('compare-address-notice');
const PICKER_CONTROLS = document.getElementById('compare-picker-controls');
const RUN_SELECT = document.getElementById('compare-run-select');
const CONFIG_SELECT = document.getElementById('compare-config-select');
const ADD_BUTTON = document.getElementById('compare-add');
const LOAD_MORE = document.getElementById('compare-load-more');
const PICKER_LIMIT = document.getElementById('compare-picker-limit');
const PICKER_ERROR = document.getElementById('compare-picker-error');

const FIGURES_CARD = document.getElementById('figures-card');
const FIGURES_ERROR = document.getElementById('figures-error');
const FIGURES_TABLE = document.getElementById('figures-table-wrap');
const WARNINGS = document.getElementById('compare-warnings');

const CURVE_CARD = document.getElementById('curve-card');
const CURVE_ERROR = document.getElementById('curve-error');
const CURVE_BASE = document.getElementById('curve-base-select');
const CURVE_X = document.getElementById('curve-x-select');
const CURVE_LINE = document.getElementById('curve-line-select');
const CURVE_LOADING = document.getElementById('curve-loading');
const CURVE_FIXED = document.getElementById('curve-fixed');
const CURVE_NO_NUMERIC = document.getElementById('curve-no-numeric');
const CURVE_CHART_WRAP = document.getElementById('curve-chart-wrap');
const CURVE_DETAILS = document.getElementById('curve-details');
const CURVE_DATA = document.getElementById('curve-data-wrap');
const CURVE_X_GROUP = document.getElementById('curve-x-group');
const CURVE_LINE_GROUP = document.getElementById('curve-line-group');

const START_CARD = document.getElementById('start-months-card');
const START_ERROR = document.getElementById('start-months-error');
const START_LOADING = document.getElementById('start-months-loading');
const START_EMPTY = document.getElementById('start-months-empty');
const START_TABLE = document.getElementById('start-months-table-wrap');
const START_DETAIL = document.getElementById('start-months-detail');

const TRAJECTORY_CARD = document.getElementById('trajectory-card');
const TRAJECTORY_MONTH = document.getElementById('trajectory-month-select');
const TRAJECTORY_LOADING = document.getElementById('trajectory-loading');
const TRAJECTORY_ERROR = document.getElementById('trajectory-error');
const TRAJECTORY_WRAP = document.getElementById('trajectory-chart-wrap');
const CHART_NOTICE = document.getElementById('compare-chart-notice');

const letters = 'ABCDEF';
const colors = ['#38bdf8', '#f59e0b', '#22c55e', '#ef4444', '#c084fc', '#f472b6'];
const dashes = [[], [6, 4], [2, 3], [10, 4, 2, 4], [12, 5], [3, 3, 8, 3]];

let selections = [];
let runOptions = new Map();
let runPagesNext = null;
let compared = null;
let currentPickerRun = null;
let pickerGeneration = 0;
let loadingMore = false;
let generation = 0;
let selectionController = null;
let trajectoryController = null;
let trajectoryGeneration = 0;
let curveController = null;
let curveGeneration = 0;
let startMonthsAnswer = null;
let curveChart = null;
let trajectoryChart = null;
let curveExportData = null;
let trajectoryExportData = null;

function fetchUrl(url, controller) {
    return fetch(url, controller ? { signal: controller.signal } : undefined).then(async response => {
        if (!response.ok) {
            const error = new Error(await readErrorMessage(response, 'Request failed'));
            error.status = response.status;
            throw error;
        }
        return response.json();
    });
}

function formatMoney(value, code) {
    if (value == null || value === '') return '-';
    const number = Number(value);
    if (!Number.isFinite(number)) return '-';
    const formatted = number.toLocaleString('en-US', { maximumFractionDigits: 0 });
    return code ? formatted + ' ' + code : formatted;
}

function formatDrawdown(value) {
    if (value == null) return '-';
    const number = Number(value);
    if (!Number.isFinite(number)) return '-';
    if (number === 0) return '0.00%';
    return '-' + (Math.abs(number) * 100).toFixed(2) + '%';
}

function formatMoneyShort(value) {
    if (value == null || !Number.isFinite(Number(value))) return '-';
    const number = Number(value);
    const abs = Math.abs(number);
    if (abs >= 1000000) return (number / 1000000).toFixed(1) + 'M';
    if (abs >= 1000) return (number / 1000).toFixed(0) + 'K';
    return String(Math.round(number));
}

function makeCell(text) {
    const td = document.createElement('td');
    td.textContent = text == null ? '-' : String(text);
    return td;
}

function makeHeader(text) {
    const th = document.createElement('th');
    th.scope = 'col';
    th.textContent = text;
    return th;
}

function selectionQuery() {
    return selections.map(item => 'c=' + encodeURIComponent(item.run + ':' + item.index)).join('&');
}

function readSelectionsFromUrl() {
    const params = new URLSearchParams(window.location.search);
    const values = params.getAll('c');
    const isValid = text =>
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:\d+$/i.test(text);
    const messages = [];
    if (values.some(text => !isValid(text))) {
        messages.push('The address has a configuration that is not valid.');
    }
    if (values.length > 6) {
        messages.push('Only the first six configurations of the address are compared.');
    }
    ADDRESS_NOTICE.textContent = messages.join(' ');
    show(ADDRESS_NOTICE, messages.length > 0);
    const chosen = new Map();
    values.slice(0, 6).filter(isValid).forEach(text => {
        const [run, index] = text.toLowerCase().split(':');
        chosen.set(run + ':' + Number(index), { run, index: Number(index) });
    });
    return Array.from(chosen.values());
}

function pushSelectionUrl() {
    const query = selectionQuery();
    history.pushState(null, '', '/compare' + (query ? '?' + query : ''));
    ADDRESS_NOTICE.textContent = '';
    show(ADDRESS_NOTICE, false);
}

function setSelection(next, push) {
    generation += 1;
    if (selectionController) selectionController.abort();
    selectionController = new AbortController();
    if (curveController) curveController.abort();
    curveGeneration += 1;
    if (trajectoryController) trajectoryController.abort();
    trajectoryGeneration += 1;
    selections = next;
    compared = null;
    startMonthsAnswer = null;
    if (push) pushSelectionUrl();
    if (curveChart) { curveChart.destroy(); curveChart = null; }
    if (trajectoryChart) { trajectoryChart.destroy(); trajectoryChart = null; }
    curveExportData = null;
    trajectoryExportData = null;
    renderChosen();
    renderSelectionState();
}

function parameterLabel(config) {
    const parameters = config.parameters || {};
    const names = Object.keys(parameters);
    if (!names.length) return 'Configuration ' + config.configuration_index;
    return names.map(name => name + ': ' + String(parameters[name])).join(' | ');
}

function findChangingNames(configurations) {
    const names = [];
    configurations.forEach(config => {
        Object.keys(config.parameters || {}).forEach(name => {
            if (!names.includes(name)) names.push(name);
        });
    });
    const changing = names.filter(name => {
        const values = configurations.map(config => JSON.stringify(
            Object.prototype.hasOwnProperty.call(config.parameters || {}, name)
                ? config.parameters[name] : null
        ));
        return new Set(values).size > 1;
    });
    return changing.length ? changing : names;
}

function renderChosen() {
    // Drawing the list again would lose the focus of its links and buttons.
    const focused = CHOSEN.contains(document.activeElement) ? document.activeElement : null;
    const focusedItem = focused && focused.closest('li');
    const focusedPosition = focusedItem ? Array.from(focusedItem.parentNode.children).indexOf(focusedItem) : 0;
    CHOSEN.replaceChildren();
    if (!selections.length) {
        show(EMPTY, true);
        updateAddState();
        if (focused) RUN_SELECT.focus();
        return;
    }
    show(EMPTY, selections.length < 2);
    const list = document.createElement('ul');
    list.className = 'compare-chosen-list';
    selections.forEach((selection, position) => {
        const item = document.createElement('li');
        item.className = 'compare-chosen-item';
        const letter = document.createElement('span');
        letter.className = 'compare-letter';
        letter.style.setProperty('--compare-color', colors[position]);
        letter.textContent = letters[position];
        const meta = document.createElement('div');
        meta.className = 'compare-config-meta';
        const comparedConfig = compared && compared.configurations
            ? compared.configurations[position] : null;
        const studyName = comparedConfig ? comparedConfig.study_name : selection.run;
        const link = document.createElement('a');
        link.href = '/results/' + encodeURIComponent(selection.run);
        link.textContent = studyName;
        const uuid = document.createElement('div');
        uuid.className = 'compare-uuid';
        uuid.textContent = selection.run.substring(0, 8);
        const params = document.createElement('div');
        const config = comparedConfig ? comparedConfig.configuration : null;
        params.textContent = config ? parameterLabel(config) : 'uuid ' + selection.run + ', index ' + selection.index;
        meta.append(link, uuid, params);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'compare-remove swr-button swr-button-secondary';
        remove.dataset.position = String(position);
        remove.textContent = 'Remove';
        remove.setAttribute('aria-label', 'Remove ' + letters[position] + ' ' + studyName);
        remove.addEventListener('click', () => removeSelection(position));
        item.append(letter, meta, remove);
        list.appendChild(item);
    });
    CHOSEN.appendChild(list);
    updateAddState();
    if (focused) {
        list.children[Math.min(focusedPosition, selections.length - 1)].querySelector(focused.tagName).focus();
    }
}

function removeSelection(position) {
    const next = selections.slice();
    next.splice(position, 1);
    setSelection(next, true);
}

function setLoadingOption(select) {
    select.replaceChildren();
    const option = document.createElement('option');
    option.value = '';
    option.disabled = true;
    option.selected = true;
    option.textContent = 'Loading...';
    select.appendChild(option);
}

// The next page starts after the last run read. If that run was deleted, read again from the
// first page until there is a new run, and keep what is already in the list.
async function readRunPage() {
    let restarts = 0;
    while (true) {
        const url = '/api/v1/runs?state=completed'
            + (runPagesNext ? '&before=' + encodeURIComponent(runPagesNext) : '');
        let answer;
        try {
            answer = await fetchUrl(url);
        } catch (error) {
            if (!runPagesNext || error.status !== 404 || restarts === 3) throw error;
            restarts += 1;
            runOptions.delete(runPagesNext);
            runPagesNext = null;
            continue;
        }
        const known = runOptions.size;
        answer.runs.forEach(run => runOptions.set(run.uuid, run));
        runPagesNext = answer.next;
        if (!restarts || runOptions.size > known || !runPagesNext) return;
    }
}

async function loadRunPages(firstLoad) {
    const selectedRun = RUN_SELECT.value || currentPickerRun;
    clearCardError(PICKER_ERROR);
    if (firstLoad) {
        runPagesNext = null;
        setLoadingOption(RUN_SELECT);
        RUN_SELECT.disabled = true;
        CONFIG_SELECT.disabled = true;
        setLoadingOption(CONFIG_SELECT);
    } else {
        setLoadingOption(RUN_SELECT);
        RUN_SELECT.disabled = true;
    }
    updateAddState();
    await readRunPage();
    show(LOAD_MORE, runPagesNext != null);
    if (!runOptions.size) {
        show(NO_RUNS, true);
        show(PICKER_CONTROLS, false);
        RUN_SELECT.disabled = true;
        CONFIG_SELECT.disabled = true;
        ADD_BUTTON.disabled = true;
        return;
    }
    show(NO_RUNS, false);
    PICKER_CONTROLS.style.display = '';
    if (firstLoad) await ensurePreselectedRun();
    populateRunSelect(selectedRun);
    if (firstLoad || currentPickerRun !== selectedRun) {
        await loadConfigurationsForRun(currentPickerRun);
    } else {
        updateAddState();
    }
}

async function ensurePreselectedRun() {
    const params = new URLSearchParams(window.location.search);
    let target = params.get('run');
    if (!target && selections.length) target = selections[selections.length - 1].run;
    if (!target) return;
    if (runOptions.has(target)) {
        currentPickerRun = target;
        return;
    }
    try {
        const run = await fetchUrl('/api/v1/runs/' + encodeURIComponent(target));
        if (run.state !== 'completed') {
            PICKER_ERROR.textContent = 'The preselected run is not completed.';
            show(PICKER_ERROR, true);
            currentPickerRun = null;
            return;
        }
        runOptions.set(run.uuid, run);
        currentPickerRun = run.uuid;
    } catch (error) {
        PICKER_ERROR.textContent = error.message || 'Failed to load the preselected run.';
        show(PICKER_ERROR, true);
    }
}

function populateRunSelect(preferredRun) {
    RUN_SELECT.replaceChildren();
    runOptions.forEach(run => {
        const option = document.createElement('option');
        option.value = run.uuid;
        option.textContent = run.study_name + ', ' + formatDateTime(run.started_at) + ', ' + run.uuid.substring(0, 8);
        RUN_SELECT.appendChild(option);
    });
    RUN_SELECT.disabled = false;
    if (preferredRun && runOptions.has(preferredRun)) RUN_SELECT.value = preferredRun;
    else if (currentPickerRun && runOptions.has(currentPickerRun)) RUN_SELECT.value = currentPickerRun;
    else RUN_SELECT.selectedIndex = 0;
    currentPickerRun = RUN_SELECT.value;
}

async function loadConfigurationsForRun(runId) {
    if (!runId) return;
    const request = ++pickerGeneration;
    currentPickerRun = runId;
    CONFIG_SELECT.disabled = true;
    setLoadingOption(CONFIG_SELECT);
    updateAddState();
    try {
        const answer = await fetchUrl('/api/v1/runs/' + encodeURIComponent(runId) + '/results');
        if (request !== pickerGeneration || currentPickerRun !== runId) return;
        const configurations = Array.isArray(answer.configurations) ? answer.configurations : [];
        const names = findChangingNames(configurations);
        CONFIG_SELECT.replaceChildren();
        configurations.forEach(config => {
            const option = document.createElement('option');
            option.value = String(config.configuration_index);
            option.textContent = names.length
                ? names.map(name => name + ': ' + String(config.parameters[name] ?? '-')).join(' | ')
                : parameterLabel(config);
            CONFIG_SELECT.appendChild(option);
        });
        CONFIG_SELECT.disabled = false;
        updateAddState();
    } catch (error) {
        if (request !== pickerGeneration || currentPickerRun !== runId) return;
        PICKER_ERROR.textContent = error.message || 'Failed to load configurations.';
        show(PICKER_ERROR, true);
        CONFIG_SELECT.replaceChildren();
    }
}

function updateAddState() {
    const atLimit = selections.length >= 6;
    const duplicate = RUN_SELECT.value && CONFIG_SELECT.value
        && selections.some(item => item.run === RUN_SELECT.value && item.index === Number(CONFIG_SELECT.value));
    ADD_BUTTON.disabled = atLimit || !RUN_SELECT.value || !CONFIG_SELECT.value
        || Boolean(duplicate) || RUN_SELECT.disabled || CONFIG_SELECT.disabled;
    show(PICKER_LIMIT, atLimit);
}

ADD_BUTTON.addEventListener('click', () => {
    if (ADD_BUTTON.disabled) return;
    setSelection(selections.concat([{ run: RUN_SELECT.value, index: Number(CONFIG_SELECT.value) }]), true);
    if (ADD_BUTTON.disabled) CONFIG_SELECT.focus();
});
RUN_SELECT.addEventListener('change', () => {
    clearCardError(PICKER_ERROR);
    loadConfigurationsForRun(RUN_SELECT.value);
});
CONFIG_SELECT.addEventListener('change', updateAddState);
LOAD_MORE.addEventListener('click', async () => {
    if (loadingMore) return;
    loadingMore = true;  // not disabled, which would lose the focus
    const hadFocus = document.activeElement === LOAD_MORE;
    try { await loadRunPages(false); }
    catch (error) {
        PICKER_ERROR.textContent = error.message || 'Failed to load runs.';
        show(PICKER_ERROR, true);
        const selectedRun = currentPickerRun;
        populateRunSelect(selectedRun);
        updateAddState();
        if (currentPickerRun !== selectedRun) await loadConfigurationsForRun(currentPickerRun);
    }
    loadingMore = false;
    if (hadFocus && runPagesNext == null) RUN_SELECT.focus();
});

function setCardError(element, message) {
    element.textContent = message;
    show(element, true);
}
function clearCardError(element) {
    element.textContent = '';
    show(element, false);
}

async function renderSelectionState() {
    const gen = generation;
    const controller = selectionController;
    [FIGURES_ERROR, CURVE_ERROR, START_ERROR, TRAJECTORY_ERROR].forEach(clearCardError);
    WARNINGS.textContent = '';
    show(WARNINGS, false);
    show(FIGURES_CARD, false);
    show(CURVE_CARD, false);
    show(START_CARD, false);
    show(TRAJECTORY_CARD, false);
    show(CHOSEN_LOADING, selections.length > 0);
    if (!selections.length) return;
    if (selections.length >= 2 && !hasChart()) showChartNotice();
    try {
        const answer = await fetchUrl('/api/v1/compare?' + selectionQuery(), controller);
        if (gen !== generation) return;
        compared = answer;
        show(CHOSEN_LOADING, false);
        renderChosen();
        if (answer.warnings.length) {
            WARNINGS.textContent = answer.warnings.map(warning => warning.message).join('\n');
            show(WARNINGS, true);
        }
        if (selections.length >= 2) {
            show(FIGURES_CARD, true);
            renderFigures(answer);
            show(CURVE_CARD, true);
            show(START_CARD, true);
            loadCurve(gen);
            loadStartMonths(gen);
        }
    } catch (error) {
        if (error.name === 'AbortError' || gen !== generation) return;
        show(CHOSEN_LOADING, false);
        renderChosen();
        setCardError(FIGURES_ERROR, error.message || 'Failed to load figures.');
    }
}

function renderFigures(answer) {
    const table = document.createElement('table');
    table.className = 'data-table';
    const thead = document.createElement('thead');
    const headerRow = document.createElement('tr');
    headerRow.appendChild(makeHeader(''));
    answer.configurations.forEach((item, position) => headerRow.appendChild(makeHeader(letters[position] + ' ' + item.study_name)));
    thead.appendChild(headerRow);
    const tbody = document.createElement('tbody');
    const rows = answer.different_parameters;
    if (!rows.length) {
        const tr = document.createElement('tr');
        const th = document.createElement('th');
        th.scope = 'row';
        th.textContent = 'Parameters';
        const same = makeCell('The parameters are the same.');
        same.colSpan = answer.configurations.length;
        tr.append(th, same);
        tbody.appendChild(tr);
    } else {
        rows.forEach(row => {
            const tr = document.createElement('tr');
            const th = document.createElement('th');
            th.scope = 'row';
            th.textContent = row.name;
            tr.appendChild(th);
            row.values.forEach(value => tr.appendChild(makeCell(value == null ? '-' : String(value))));
            tbody.appendChild(tr);
        });
    }
    const figureRows = [
        ['Simulations', 'simulations', null],
        ['Success rate', 'success_rate', 'success'],
        ['Lowest final wealth', 'lowest_final_wealth', 'money'],
        ['Median final wealth', 'median_final_wealth', 'money'],
        ['Mean final wealth', 'mean_final_wealth', 'money'],
        ['Highest final wealth', 'highest_final_wealth', 'money'],
        ['Worst drawdown', 'worst_drawdown', 'drawdown'],
        ['Mean max drawdown', 'mean_max_drawdown', 'drawdown'],
    ];
    figureRows.forEach(([label, key, kind]) => {
        const tr = document.createElement('tr');
        const th = document.createElement('th');
        th.scope = 'row';
        th.textContent = label;
        tr.appendChild(th);
        answer.configurations.forEach(item => {
            let value = item.configuration[key];
            if (kind === 'success' && value != null) value = (Number(value) * 100).toFixed(1) + '%';
            if (kind === 'money') value = formatMoney(value, answer.currency);
            if (kind === 'drawdown') value = formatDrawdown(value);
            tr.appendChild(makeCell(value));
        });
        tbody.appendChild(tr);
    });
    table.append(thead, tbody);
    FIGURES_TABLE.replaceChildren(table);
}

async function loadCurve(gen) {
    CURVE_BASE.replaceChildren();
    selections.forEach((selection, position) => {
        const option = document.createElement('option');
        option.value = String(position);
        option.textContent = letters[position];
        CURVE_BASE.appendChild(option);
    });
    CURVE_BASE.value = '0';
    await requestCurve(gen, null, null);
}

async function requestCurve(gen, x, line) {
    if (!selections.length) return;
    if (curveController) curveController.abort();
    curveController = new AbortController();
    const request = ++curveGeneration;
    clearCardError(CURVE_ERROR);
    CURVE_FIXED.textContent = '';
    show(CURVE_NO_NUMERIC, false);
    const position = Number(CURVE_BASE.value || 0);
    const base = selections[position] || selections[0];
    const params = new URLSearchParams();
    params.set('run', base.run);
    params.set('index', String(base.index));
    if (x) params.set('x', x);
    if (line !== null && line !== undefined) params.set('line', line);
    show(CURVE_LOADING, true);
    show(CURVE_CHART_WRAP, false);
    show(CURVE_DETAILS, false);
    try {
        const answer = await fetchUrl('/api/v1/compare/curve?' + params.toString(), curveController);
        if (gen !== generation || request !== curveGeneration) return;
        show(CURVE_LOADING, false);
        renderCurve(answer);
    } catch (error) {
        if (error.name === 'AbortError' || gen !== generation || request !== curveGeneration) return;
        show(CURVE_LOADING, false);
        setCardError(CURVE_ERROR, error.message || 'Failed to load success curve.');
    }
}

function renderCurve(answer) {
    const fixedEntries = Object.entries(answer.fixed);
    CURVE_FIXED.textContent = fixedEntries.length
        ? 'Fixed: ' + fixedEntries.map(([name, value]) => name + ': ' + String(value)).join(' | ')
        : '';
    CURVE_X.replaceChildren();
    answer.x_parameters.forEach(name => {
        const option = document.createElement('option');
        option.value = name;
        option.textContent = name;
        CURVE_X.appendChild(option);
    });
    CURVE_LINE.replaceChildren();
    const none = document.createElement('option');
    none.value = '';
    none.textContent = 'None';
    CURVE_LINE.appendChild(none);
    answer.line_parameters.filter(name => name !== answer.x).forEach(name => {
        const option = document.createElement('option');
        option.value = name;
        option.textContent = name;
        CURVE_LINE.appendChild(option);
    });
    CURVE_X.value = answer.x == null ? '' : answer.x;
    CURVE_LINE.value = answer.line == null ? '' : answer.line;
    if (answer.x == null) {
        if (curveChart) { curveChart.destroy(); curveChart = null; }
        show(CURVE_X_GROUP, false);
        show(CURVE_LINE_GROUP, false);
        show(CURVE_NO_NUMERIC, true);
        show(CURVE_CHART_WRAP, false);
        show(CURVE_DETAILS, false);
        return;
    }
    show(CURVE_NO_NUMERIC, false);
    show(CURVE_X_GROUP, true);
    show(CURVE_LINE_GROUP, true);
    renderCurveChart(answer);
}

function renderCurveChart(answer) {
    const table = document.createElement('table');
    table.className = 'data-table';
    const lines = answer.lines;
    const allX = [];
    lines.forEach(line => line.points.forEach(point => {
        if (!allX.includes(point.x) && !allX.some(value => Number(value) === Number(point.x))) allX.push(point.x);
    }));
    allX.sort((a, b) => Number(a) - Number(b));
    const thead = document.createElement('thead');
    const hr = document.createElement('tr');
    hr.appendChild(makeHeader(answer.x));
    lines.forEach(line => hr.appendChild(makeHeader(line.value == null ? 'None' : String(line.value))));
    thead.appendChild(hr);
    const tbody = document.createElement('tbody');
    allX.forEach(x => {
        const tr = document.createElement('tr');
        const rowHeader = makeHeader(String(x));
        rowHeader.scope = 'row';
        tr.appendChild(rowHeader);
        lines.forEach(line => {
            const point = line.points.find(candidate => Number(candidate.x) === Number(x));
            tr.appendChild(makeCell(point && point.success_rate != null
                ? (Number(point.success_rate) * 100).toFixed(1) + '%' : '-'));
        });
        tbody.appendChild(tr);
    });
    table.append(thead, tbody);
    CURVE_DATA.replaceChildren(table);
    show(CURVE_DETAILS, true);
    if (curveChart) { curveChart.destroy(); curveChart = null; }

    if (!hasChart()) {
        show(CURVE_CHART_WRAP, false);
        showChartNotice();
        return;
    }
    show(CURVE_CHART_WRAP, true);
    curveChart = new Chart(document.getElementById('curve-chart'), {
        type: 'line',
        data: {
            datasets: lines.map((line, index) => ({
                label: answer.line == null
                    ? 'Success rate'
                    : answer.line + ': ' + (line.value == null ? 'None' : String(line.value)),
                data: line.points.map(point => ({
                    x: point.x,
                    y: point.success_rate == null ? null : Number(point.success_rate) * 100,
                    successes: point.successes,
                    simulations: point.simulations,
                })),
                borderColor: colors[index % colors.length],
                backgroundColor: colors[index % colors.length],
                borderDash: dashes[index % dashes.length],
                tension: 0,
                pointRadius: 3,
            })),
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { type: 'linear', title: { display: true, text: answer.x, color: '#94a3b8' }, ticks: { color: '#94a3b8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
                y: { min: 0, max: 100, title: { display: true, text: 'Success rate (%)', color: '#94a3b8' }, ticks: { color: '#94a3b8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
            },
            plugins: {
                legend: { labels: { color: '#94a3b8' } },
                tooltip: { callbacks: { label(context) {
                    const point = context.raw;
                    return context.dataset.label + ': ' + context.parsed.y.toFixed(1) + '% (' + point.successes + '/' + point.simulations + ')';
                } } },
            },
        },
    });
    const fixedNames = Object.keys(answer.fixed || {});
    const curveColumns = [answer.x];
    if (answer.line != null) curveColumns.push(answer.line);
    curveColumns.push('successes', 'simulations', 'success_rate');
    curveColumns.push(...fixedNames);
    const curveRows = [];
    lines.forEach(line => {
        line.points.forEach(point => {
            const row = [point.x];
            if (answer.line != null) row.push(line.value);
            row.push(point.successes, point.simulations, point.success_rate);
            fixedNames.forEach(name => row.push(answer.fixed[name]));
            curveRows.push(row);
        });
    });
    curveExportData = {
        chart: curveChart,
        name: 'success-curve',
        details: answer.fixed,
        columns: curveColumns,
        rows: curveRows,
        runs: [{ run: selections[Number(CURVE_BASE.value)].run, configuration: null, label: null }],
    };
}

CURVE_BASE.addEventListener('change', () => {
    const gen = generation;
    requestCurve(gen, null, null);
});
CURVE_X.addEventListener('change', () => {
    const line = CURVE_LINE.value === CURVE_X.value
        ? undefined : CURVE_LINE.value;
    requestCurve(generation, CURVE_X.value, line);
});
CURVE_LINE.addEventListener('change', () => {
    const line = CURVE_LINE.value === '' ? '' : CURVE_LINE.value;
    requestCurve(generation, CURVE_X.value, line);
});

async function loadStartMonths(gen) {
    clearCardError(START_ERROR);
    show(START_LOADING, true);
    show(START_EMPTY, false);
    START_TABLE.replaceChildren();
    START_DETAIL.replaceChildren();
    show(START_TABLE, false);
    show(TRAJECTORY_CARD, false);
    try {
        const params = selectionQuery();
        const answer = await fetchUrl('/api/v1/compare/start-months?' + params, selectionController);
        if (gen !== generation) return;
        startMonthsAnswer = answer;
        show(START_LOADING, false);
        renderStartMonths(answer);
        if (answer.warnings.length) {
            const existing = WARNINGS.textContent ? WARNINGS.textContent + '\n' : '';
            WARNINGS.textContent = existing + answer.warnings.map(warning => warning.message).join('\n');
            show(WARNINGS, true);
        }
    } catch (error) {
        if (error.name === 'AbortError' || gen !== generation) return;
        show(START_LOADING, false);
        show(START_TABLE, false);
        START_TABLE.replaceChildren();
        START_DETAIL.replaceChildren();
        show(TRAJECTORY_CARD, false);
        if (trajectoryChart) { trajectoryChart.destroy(); trajectoryChart = null; }
        setCardError(START_ERROR, error.message || 'Failed to load start months.');
    }
}

function renderStartMonths(answer) {
    START_TABLE.replaceChildren();
    START_DETAIL.replaceChildren();
    show(START_EMPTY, false);
    if (answer.pairs.every(pair => !pair.common)) {
        START_EMPTY.textContent = 'They have no start month in common.';
        show(START_EMPTY, true);
        show(START_TABLE, false);
        show(TRAJECTORY_CARD, false);
        return;
    }
    const table = document.createElement('table');
    table.className = 'data-table';
    const thead = document.createElement('thead');
    const header = document.createElement('tr');
    header.appendChild(makeHeader('Fails in'));
    for (let index = 0; index < selections.length; index += 1) {
        header.appendChild(makeHeader('but not in ' + letters[index]));
    }
    thead.appendChild(header);
    const tbody = document.createElement('tbody');
    let firstPair = null;
    for (let failingIndex = 0; failingIndex < selections.length; failingIndex += 1) {
        const tr = document.createElement('tr');
        const rowHeader = document.createElement('th');
        rowHeader.scope = 'row';
        rowHeader.textContent = letters[failingIndex];
        tr.appendChild(rowHeader);
        for (let survivingIndex = 0; survivingIndex < selections.length; survivingIndex += 1) {
            const td = document.createElement('td');
            if (failingIndex === survivingIndex) {
                td.textContent = '';
            } else {
                const pair = answer.pairs.find(item =>
                    item.failing === failingIndex && item.surviving === survivingIndex);
                const count = pair ? pair.start_months.length : 0;
                const common = pair ? pair.common : 0;
                if (!count) td.textContent = '0';
                else {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'swr-button swr-button-secondary';
                    button.dataset.failing = String(failingIndex);
                    button.dataset.surviving = String(survivingIndex);
                    button.textContent = count + ' of ' + common;
                    button.setAttribute('aria-pressed', 'false');
                    button.setAttribute('aria-label',
                        count + ' start months fail in ' + letters[failingIndex]
                        + ' but not in ' + letters[survivingIndex] + ', of ' + common + '.');
                    button.addEventListener('click', () => openPair(failingIndex, survivingIndex, button));
                    td.appendChild(button);
                    if (!firstPair) firstPair = { failingIndex, survivingIndex };
                }
            }
            tr.appendChild(td);
        }
        tbody.appendChild(tr);
    }
    table.append(thead, tbody);
    START_TABLE.appendChild(table);
    show(START_TABLE, true);
    if (!firstPair) {
        START_EMPTY.textContent = 'The same start months fail in all of them.';
        show(START_EMPTY, true);
    } else openPair(firstPair.failingIndex, firstPair.survivingIndex, null);

    setupTrajectory(answer);
}

function openPair(failingIndex, survivingIndex, clicked) {
    START_DETAIL.replaceChildren();
    START_TABLE.querySelectorAll('button').forEach(button => {
        const active = clicked
            ? button === clicked
            : button.dataset.failing === String(failingIndex)
                && button.dataset.surviving === String(survivingIndex);
        button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    const pair = startMonthsAnswer.pairs.find(item =>
        item.failing === failingIndex && item.surviving === survivingIndex);
    if (!pair) return;
    const byYear = new Map();
    pair.start_months.forEach(month => {
        const year = month.substring(0, 4);
        if (!byYear.has(year)) byYear.set(year, []);
        byYear.get(year).push(formatMonthName(month));
    });
    byYear.forEach((months, year) => {
        const line = document.createElement('div');
        line.className = 'start-month-detail';
        line.textContent = year + ': ' + months.join(', ');
        START_DETAIL.appendChild(line);
    });
}

function formatMonthName(month) {
    const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const number = Number(String(month).substring(5, 7));
    return names[number - 1] || String(month);
}

function setupTrajectory(answer) {
    if (!answer.start_months.length) return;
    const common = new Set(answer.start_months.map(item => item.month));
    let initial = answer.start_months[0].month;
    // A month of a pair may be missing in a third configuration.
    for (const pair of answer.pairs) {
        const month = pair.start_months.find(item => common.has(item));
        if (month) {
            initial = month;
            break;
        }
    }
    TRAJECTORY_MONTH.replaceChildren();
    answer.start_months.forEach(item => {
        const option = document.createElement('option');
        option.value = item.month;
        option.textContent = item.month;
        TRAJECTORY_MONTH.appendChild(option);
    });
    TRAJECTORY_MONTH.value = initial;
    show(TRAJECTORY_CARD, true);
    loadTrajectories(initial);
}

TRAJECTORY_MONTH.addEventListener('change', () => loadTrajectories(TRAJECTORY_MONTH.value));

async function loadTrajectories(month) {
    if (trajectoryController) trajectoryController.abort();
    trajectoryController = new AbortController();
    const gen = ++trajectoryGeneration;
    clearCardError(TRAJECTORY_ERROR);
    show(TRAJECTORY_LOADING, true);
    show(TRAJECTORY_WRAP, false);
    if (trajectoryChart) { trajectoryChart.destroy(); trajectoryChart = null; }
    trajectoryExportData = null;
    const startAnswer = startMonthsAnswer;
    if (!startAnswer) return;
    const start = startAnswer.start_months.find(item => item.month === month);
    if (!start) return;
    const datasets = [];
    const errors = [];
    const trajectoryRows = [];
    const trajectoryRuns = [];
    for (let position = 0; position < selections.length; position += 1) {
        if (gen !== trajectoryGeneration) return;
        const selection = selections[position];
        const cohort = start.cohort_indexes[position];
        const url = '/api/v1/runs/' + encodeURIComponent(selection.run)
            + '/configurations/' + selection.index
            + '/trajectories/' + cohort;
        try {
            const answer = await fetchUrl(url, trajectoryController);
            if (gen !== trajectoryGeneration) return;
            datasets.push({
                label: letters[position] + ' ' + (compared && compared.configurations[position]
                    ? compared.configurations[position].study_name : selection.run),
                data: answer.months.map((item, index) => ({ x: index, y: Number(item.wealth) })),
                borderColor: colors[position % colors.length],
                backgroundColor: colors[position % colors.length],
                borderDash: dashes[position % dashes.length],
                tension: 0,
                pointRadius: 0,
            });
            trajectoryRuns.push({
                run: selection.run,
                configuration: selection.index,
                label: letters[position],
            });
            answer.months.forEach((item, index) => {
                trajectoryRows.push([
                    letters[position],
                    month,
                    index,
                    item.date,
                    item.wealth,
                    compared ? compared.currency : null,
                ]);
            });
        } catch (error) {
            if (error.name === 'AbortError' || gen !== trajectoryGeneration) return;
            errors.push(letters[position] + ': ' + (error.message || 'Failed to load trajectory.'));
        }
    }
    show(TRAJECTORY_LOADING, false);
    if (errors.length) setCardError(TRAJECTORY_ERROR, errors.join('\n'));
    if (!hasChart()) {
        show(TRAJECTORY_WRAP, false);
        showChartNotice();
        return;
    }
    if (datasets.length) {
        show(TRAJECTORY_WRAP, true);
        trajectoryChart = new Chart(document.getElementById('trajectory-chart'), {
            type: 'line',
            data: { datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    x: { type: 'linear', title: { display: true, text: 'Month number', color: '#94a3b8' }, ticks: { color: '#94a3b8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
                    y: { title: { display: true, text: compared.currency, color: '#94a3b8' }, ticks: { color: '#94a3b8', callback: value => formatMoneyShort(value) }, grid: { color: 'rgba(255,255,255,0.05)' } },
                },
                plugins: {
                    legend: { labels: { color: '#94a3b8' } },
                    tooltip: { callbacks: { label(context) { return context.dataset.label + ': ' + formatMoney(context.parsed.y, compared ? compared.currency : null); } } },
                },
            },
        });
        trajectoryExportData = {
            chart: trajectoryChart,
            name: 'start-month-trajectories',
            details: { start_month: month },
            columns: ['configuration', 'start_month', 'month', 'date', 'wealth', 'currency'],
            rows: trajectoryRows,
            runs: trajectoryRuns,
        };
    }
}

function hasChart() {
    return typeof window.Chart !== 'undefined' && typeof window.Chart === 'function';
}
FbfExport.chartButtons(document.getElementById('curve-chart'), function () {
    return curveChart && curveExportData;
});
FbfExport.chartButtons(document.getElementById('trajectory-chart'), function () {
    return trajectoryChart && trajectoryExportData;
});
function showChartNotice() {
    if (CHART_NOTICE.textContent) return;
    CHART_NOTICE.textContent = 'Chart.js could not be loaded. Tables and lists are still available.';
    show(CHART_NOTICE, true);
}

async function initialize() {
    setSelection(readSelectionsFromUrl(), false);
    try {
        await loadRunPages(true);
    } catch (error) {
        PICKER_ERROR.textContent = error.message || 'Failed to load completed runs.';
        show(PICKER_ERROR, true);
    }
}

window.addEventListener('popstate', () => setSelection(readSelectionsFromUrl(), false));

initialize();
