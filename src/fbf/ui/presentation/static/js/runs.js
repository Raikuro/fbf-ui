function show(element, visible) {
    element.style.display = visible ? 'block' : 'none';
}

async function readErrorMessage(response, fallback) {
    try {
        const data = await response.json();
        const detail = data && data.detail;
        if (detail && detail.error && detail.error.message) {
            return String(detail.error.message);
        }
        if (Array.isArray(detail) && detail.length) {
            const first = detail[0];
            if (first && first.loc) {
                const location = Array.isArray(first.loc) && first.loc.length > 1
                    ? first.loc.slice(1).join('.') + ': '
                    : '';
                return location + String(first.msg || 'Invalid request');
            }
            if (detail[0] && detail[0].msg) return String(detail[0].msg);
        }
        if (typeof detail === 'string' && detail) return detail;
    } catch (error) {
        // Use the fallback when the response is not JSON.
    }
    return fallback || 'Request failed';
}

function formatDateTime(value) {
    if (!value) return '-';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '-';
    const pad = number => String(number).padStart(2, '0');
    return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate())
        + ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes()) + ':' + pad(date.getSeconds());
}

function formatProgress(value) {
    if (typeof value !== 'number' || Number.isNaN(value)) return '0.0%';
    return value.toFixed(1) + '%';
}

function allowedRunActions(state) {
    return {
        pause: state === 'queued' || state === 'running',
        resume: state === 'paused' || state === 'failed',
        cancel: state === 'queued' || state === 'running' || state === 'paused',
        delete: state === 'completed' || state === 'failed' || state === 'cancelled',
    };
}

// Move the focus to the first action that can be used, or to the fallback when there is none.
function focusFirstAction(container, fallback) {
    const usable = Array.from(container.querySelectorAll('button, a'))
        .find(item => item.offsetParent !== null && !item.disabled);
    (usable || fallback).focus();
}

// Update the actions, and do not lose the focus if the one that had it is now hidden.
function keepActionFocus(container, fallback, update) {
    const focused = container.contains(document.activeElement) ? document.activeElement : null;
    update();
    if (focused && focused.offsetParent === null) focusFirstAction(container, fallback);
}

async function postRunAction(uuid, action) {
    const response = await fetch('/api/v1/runs/' + encodeURIComponent(uuid) + '/' + action, {
        method: 'POST',
    });
    if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Failed to ' + action + ' run'));
    }
    return response.json();
}

async function deleteRun(uuid) {
    const response = await fetch('/api/v1/runs/' + encodeURIComponent(uuid), {
        method: 'DELETE',
    });
    if (response.status === 404) return;
    if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Failed to delete run'));
    }
}
