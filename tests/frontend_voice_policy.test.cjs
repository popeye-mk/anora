const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function extractFunctionSource(scriptText, functionName) {
    const startToken = `function ${functionName}(`;
    const start = scriptText.indexOf(startToken);
    if (start === -1) {
        throw new Error(`Could not find function: ${functionName}`);
    }

    const braceStart = scriptText.indexOf('{', start);
    if (braceStart === -1) {
        throw new Error(`Could not find opening brace for: ${functionName}`);
    }

    let depth = 0;
    for (let i = braceStart; i < scriptText.length; i += 1) {
        const ch = scriptText[i];
        if (ch === '{') {
            depth += 1;
        } else if (ch === '}') {
            depth -= 1;
            if (depth === 0) {
                return scriptText.slice(start, i + 1);
            }
        }
    }

    throw new Error(`Could not find closing brace for: ${functionName}`);
}

function buildPolicyContext(langValue, withSpeechSynthesis = true) {
    const htmlPath = path.join(__dirname, '..', 'data', 'console.html');
    const html = fs.readFileSync(htmlPath, 'utf8');
    const scriptStart = html.lastIndexOf('<script>');
    const scriptEnd = html.lastIndexOf('</script>');
    if (scriptStart === -1 || scriptEnd === -1 || scriptEnd <= scriptStart) {
        throw new Error('Could not locate inline script in data/console.html');
    }

    const scriptText = html.slice(scriptStart + '<script>'.length, scriptEnd);
    const sources = [
        extractFunctionSource(scriptText, 'getSelectedLanguageCode'),
        extractFunctionSource(scriptText, 'getActiveVoiceEngine'),
        extractFunctionSource(scriptText, 'shouldUseGuiSpeech')
    ].join('\n\n');

    const context = {
        langEl: { value: langValue },
        window: withSpeechSynthesis ? { speechSynthesis: {} } : {}
    };

    vm.createContext(context);
    vm.runInContext(sources, context);
    return context;
}

test('English uses Piper backend policy (en_GB-alba neural voice)', () => {
    const ctx = buildPolicyContext('en', true);
    assert.equal(ctx.getActiveVoiceEngine(), 'piper');
    assert.equal(ctx.shouldUseGuiSpeech(), false);
});

test('Dutch uses Piper backend policy', () => {
    const ctx = buildPolicyContext('nl', true);
    assert.equal(ctx.getActiveVoiceEngine(), 'piper');
    assert.equal(ctx.shouldUseGuiSpeech(), false);
});

test('French uses Piper backend policy', () => {
    const ctx = buildPolicyContext('fr', true);
    assert.equal(ctx.getActiveVoiceEngine(), 'piper');
    assert.equal(ctx.shouldUseGuiSpeech(), false);
});

test('Unknown language falls back to English policy path (Piper)', () => {
    const ctx = buildPolicyContext('de', true);
    assert.equal(ctx.getSelectedLanguageCode(), 'en');
    assert.equal(ctx.getActiveVoiceEngine(), 'piper');
    assert.equal(ctx.shouldUseGuiSpeech(), false);
});
