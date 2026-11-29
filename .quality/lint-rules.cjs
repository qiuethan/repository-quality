// Run a single explicit native rule without loading the repository's ESLint config.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const fromProject = createRequire(path.join(process.cwd(), 'package.json'));

function tsComponent(key) {
  const name = key === 'parser' ? '@typescript-eslint/parser' : '@typescript-eslint/eslint-plugin';
  try { return fromProject(name); }
  catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') throw error;
    return fromProject('typescript-eslint')[key];
  }
}

function scan(rule, paths) {
  const {Linter} = fromProject('eslint');
  if (Number(Linter.version.split('.')[0]) < 9) throw Error('ESLint 9 or later is required');
  const linter = new Linter({cwd: process.cwd()});
  const prefix = rule.slice(0, rule.lastIndexOf('/'));
  const typed = rule === '@typescript-eslint/no-floating-promises';
  const plugin = typed ? tsComponent('plugin') : fromProject(
    prefix === 'jest' ? 'eslint-plugin-jest' : '@eslint-community/eslint-plugin-eslint-comments'
  );
  const findings = [];
  const errors = [];
  for (const file of paths) {
    try {
      const ts = /\.[cm]?tsx?$/.test(file);
      const languageOptions = {
        sourceType: /\.c[jt]s$/.test(file) ? 'commonjs' : 'module',
        parserOptions: {ecmaFeatures: {jsx: true}},
      };
      if (ts) languageOptions.parser = tsComponent('parser');
      if (typed) Object.assign(languageOptions.parserOptions, {projectService: true, tsconfigRootDir: process.cwd()});
      const config = [{
        files: ['**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
        plugins: {[prefix]: plugin}, languageOptions,
        rules: {[rule]: 'error'},
        linterOptions: {noInlineConfig: true, reportUnusedDisableDirectives: false},
      }];
      const messages = linter.verify(fs.readFileSync(file, 'utf8'), config, {filename: file});
      for (const m of messages) {
        if (m.ruleId === rule) {
          findings.push({path: file, line: m.line, end_line: m.endLine || m.line, message: m.message});
        } else if (m.fatal || m.severity === 2 || !m.line) {
          errors.push(file + ': ' + m.message);
        }
      }
    } catch (error) {
      errors.push(file + ': ' + error.message);
    }
  }
  return {findings, errors};
}

try {
  const {rule, files} = JSON.parse(fs.readFileSync(0, 'utf8'));
  process.stdout.write(JSON.stringify(scan(rule, files)));
} catch (error) {
  process.stderr.write(error.message + '\n');
  process.exitCode = 2;
}
