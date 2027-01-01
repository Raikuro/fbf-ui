// Helpers shared by every page. Each of these has one copy here.

function show(element, visible) {
    element.style.display = visible ? 'block' : 'none';
}

async function readErrorResponse(response, fallback) {
    try {
        const data = await response.json();
        const detail = data && data.detail;
        if (detail && detail.error) {
            const code = detail.error.code ? String(detail.error.code) : null;
            if (detail.error.message) return { message: String(detail.error.message), code: code };
        }
        if (Array.isArray(detail) && detail.length) {
            const first = detail[0];
            if (first && first.msg) {
                const where = Array.isArray(first.loc) && first.loc.length > 1
                    ? first.loc.slice(1).join('.') + ': '
                    : '';
                return { message: where + String(first.msg), code: null };
            }
        }
        if (typeof detail === 'string' && detail) return { message: detail, code: null };
    } catch (error) {
        // Use the fallback when the response is not JSON.
    }
    return { message: fallback || 'Request failed', code: null };
}

async function readErrorMessage(response, fallback) {
    const detail = await readErrorResponse(response, fallback);
    return detail.message;
}

async function fetchJson(url, options) {
    const response = await fetch(url, options);
    if (!response.ok) {
        const detail = await readErrorResponse(response, 'Request failed');
        const error = new Error(detail.message);
        error.status = response.status;
        error.code = detail.code;
        throw error;
    }
    return response.json();
}

function formatDateTime(value) {
    if (!value) return '-';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '-';
    const pad = number => String(number).padStart(2, '0');
    return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate())
        + ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes()) + ':' + pad(date.getSeconds());
}

function formatMoney(value, code) {
    if (value == null || value === '') return '-';
    const number = Number(value);
    if (!Number.isFinite(number)) return '-';
    const formatted = number.toLocaleString('en-US', { maximumFractionDigits: 0 });
    return code ? formatted + ' ' + code : formatted;
}

function formatMoneyShort(value) {
    if (value == null || !Number.isFinite(Number(value))) return '-';
    const number = Number(value);
    const abs = Math.abs(number);
    if (abs >= 1000000) return (number / 1000000).toFixed(1) + 'M';
    if (abs >= 1000) return (number / 1000).toFixed(0) + 'K';
    return String(Math.round(number));
}

function formatDrawdown(value) {
    if (value == null) return '-';
    const number = Number(value);
    if (!Number.isFinite(number)) return '-';
    if (number === 0) return '0.00%';
    return '-' + (Math.abs(number) * 100).toFixed(2) + '%';
}

function parseDecimal(raw) {
    var text = String(raw == null ? '' : raw).trim();
    if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(text)) {
        return null;
    }
    var negative = false;
    if (text[0] === '+' || text[0] === '-') {
        negative = text[0] === '-';
        text = text.slice(1);
    }
    var exponent = 0;
    var eIndex = text.search(/[eE]/);
    if (eIndex !== -1) {
        exponent = parseInt(text.slice(eIndex + 1), 10);
        text = text.slice(0, eIndex);
    }
    var dot = text.indexOf('.');
    var digits;
    var pointPos;
    if (dot === -1) {
        digits = text;
        pointPos = text.length + exponent;
    } else {
        digits = text.slice(0, dot) + text.slice(dot + 1);
        pointPos = dot + exponent;
    }
    var lead = 0;
    while (lead < digits.length - 1 && digits[lead] === '0') {
        lead += 1;
        pointPos -= 1;
    }
    digits = digits.slice(lead);
    if (digits === '0') {
        negative = false;
    }
    return { negative: negative, digits: digits, pointPos: pointPos };
}

function normalizeInteger(part) {
    var index = 0;
    while (index < part.length - 1 && part[index] === '0') {
        index += 1;
    }
    return part.slice(index) || '0';
}

function isPlainDecimal(raw) {
    var text = String(raw == null ? '' : raw).trim();
    return text.length > 0 && text.length <= 32 && /^\d+(\.\d+)?$/.test(text);
}

function isPlainWholeNumber(raw) {
    var text = String(raw == null ? '' : raw).trim();
    return text.length > 0 && text.length <= 32 && /^\d+$/.test(text);
}

function numericText(value) {
    if (value === null || value === undefined || typeof value === 'boolean') {
        return null;
    }
    if (typeof value === 'number') {
        return Number.isFinite(value) ? String(value) : null;
    }
    if (typeof value !== 'string') {
        return null;
    }
    var text = value.trim();
    if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(text)) {
        return null;
    }
    var numeric = Number(text);
    return Number.isFinite(numeric) ? text : null;
}

function shiftDecimalExact(raw, shift) {
    var text = String(raw == null ? '' : raw).trim();
    var dot = text.indexOf('.');
    var intPart = dot === -1 ? text : text.slice(0, dot);
    var fracPart = dot === -1 ? '' : text.slice(dot + 1);
    var digits = intPart + fracPart;
    if (/^0+$/.test(digits)) {
        return '0';
    }
    var pointPos = intPart.length + shift;
    var intDigits;
    var fracDigits;
    if (pointPos <= 0) {
        intDigits = '0';
        fracDigits = '0'.repeat(-pointPos) + digits;
    } else if (pointPos >= digits.length) {
        intDigits = digits + '0'.repeat(pointPos - digits.length);
        fracDigits = '';
    } else {
        intDigits = digits.slice(0, pointPos);
        fracDigits = digits.slice(pointPos);
    }
    intDigits = normalizeInteger(intDigits);
    return fracDigits ? intDigits + '.' + fracDigits : intDigits;
}

function formatDecimal(raw, shift, decimals, trimTrailing) {
    var parsed = parseDecimal(raw);
    if (!parsed) {
        return String(raw == null ? '' : raw).trim();
    }
    var pos = parsed.pointPos + shift;
    var intDigits;
    var fracDigits;
    if (pos <= 0) {
        intDigits = '0';
        fracDigits = '0'.repeat(-pos) + parsed.digits;
    } else if (pos >= parsed.digits.length) {
        intDigits = parsed.digits + '0'.repeat(pos - parsed.digits.length);
        fracDigits = '';
    } else {
        intDigits = parsed.digits.slice(0, pos);
        fracDigits = parsed.digits.slice(pos);
    }
    intDigits = normalizeInteger(intDigits);
    var frac = decimals > 0
        ? (fracDigits + '0'.repeat(decimals)).slice(0, decimals)
        : '';
    var result = decimals > 0 ? intDigits + '.' + frac : intDigits;
    if (decimals > 0 && trimTrailing) {
        result = result.replace(/0+$/, '').replace(/\.$/, '');
    }
    if (parsed.negative && !/^0(\.0*)?$/.test(result)) {
        result = '-' + result;
    }
    return result;
}

function percentToFraction(raw) {
    return shiftDecimalExact(raw, -2);
}

function formatPercentFixed(value, decimals) {
    if (numericText(value) === null) {
        return '—';
    }
    return formatDecimal(value, 2, decimals, false) + '%';
}

function formatRoundedScaled(value, shift, decimals) {
    if (numericText(value) === null) {
        return null;
    }
    var truncated = formatDecimal(value, shift, decimals + 1, false);
    if (decimals < 0) {
        return truncated;
    }
    var negative = truncated.charAt(0) === '-';
    if (negative) {
        truncated = truncated.slice(1);
    }
    var parts = truncated.split('.');
    var intPart = parts[0] || '0';
    var fracPart = parts[1] || '';
    var roundDigit = fracPart.length > decimals
        ? parseInt(fracPart.charAt(decimals), 10)
        : 0;
    var kept = fracPart.slice(0, decimals);
    if (roundDigit >= 5) {
        if (decimals === 0) {
            intPart = String(parseInt(intPart, 10) + 1);
        } else {
            var number = parseInt(kept, 10) || 0;
            number += 1;
            var limit = Math.pow(10, decimals);
            if (number >= limit) {
                intPart = String(parseInt(intPart, 10) + 1);
                number -= limit;
            }
            kept = String(number).padStart(decimals, '0');
        }
    }
    var result = decimals > 0 ? intPart + '.' + kept : intPart;
    if (negative && !/^0(\.0*)?$/.test(result)) {
        result = '-' + result;
    }
    return result;
}

function formatPercentRounded(value, decimals) {
    var result = formatRoundedScaled(value, 2, decimals);
    return result === null ? '—' : result + '%';
}

function formatPercentNumberRounded(value, decimals) {
    var result = formatRoundedScaled(value, 0, decimals);
    return result === null ? '—' : result + '%';
}

function trimPercentBody(body) {
    while (body.indexOf('.') !== -1 && body.charAt(body.length - 1) === '0') {
        body = body.slice(0, -1);
    }
    if (body.charAt(body.length - 1) === '.') {
        body = body.slice(0, -1);
    }
    return body;
}

function trimRateBody(body) {
    var dot = body.indexOf('.');
    if (dot !== -1) {
        while (body.length - dot - 1 > 2 && body.charAt(body.length - 1) === '0') {
            body = body.slice(0, -1);
        }
    }
    return body;
}

function formatPercentUpTo(value, maxDecimals) {
    var rounded = formatPercentRounded(value, maxDecimals);
    if (rounded === '—') {
        return rounded;
    }
    return trimPercentBody(rounded.slice(0, -1)) + '%';
}

function formatRatePercent(value) {
    var rounded = formatPercentRounded(value, 4);
    if (rounded === '—') {
        return rounded;
    }
    return trimRateBody(rounded.slice(0, -1)) + '%';
}

function formatRatePercentNumber(value) {
    var rounded = formatPercentNumberRounded(value, 4);
    if (rounded === '—') {
        return rounded;
    }
    return trimRateBody(rounded.slice(0, -1)) + '%';
}

function formatPercentLimit(value) {
    if (numericText(value) === null) {
        return String(value == null ? '' : value);
    }
    return formatDecimal(value, 2, 20, true);
}

function hasChart() {
    return typeof window.Chart === 'function';
}

function destroyChart(chart) {
    if (chart && typeof chart.destroy === 'function') {
        chart.destroy();
    }
    return null;
}

function makeCell(text) {
    const td = document.createElement('td');
    td.textContent = text == null ? '-' : String(text);
    return td;
}
