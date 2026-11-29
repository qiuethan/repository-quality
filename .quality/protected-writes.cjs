// Inspect the consumer's TypeScript program without importing application code.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');

function scan(root, scope, fields) {
  const ts = createRequire(path.join(root, 'package.json'))('typescript');
  const config = path.join(root, 'tsconfig.json');
  const loaded = ts.readConfigFile(config, ts.sys.readFile);
  const parsed = ts.parseJsonConfigFileContent(loaded.config || {}, ts.sys, root, {}, config);
  const errors = loaded.error ? [loaded.error] : parsed.errors;
  if (errors.length) throw new Error(ts.flattenDiagnosticMessageText(errors[0].messageText, '\n'));
  const program = ts.createProgram(parsed.fileNames, parsed.options);
  const checker = program.getTypeChecker();
  const findings = [];
  const sdkWrites = new Set(['insert', 'update', 'upsert']);
  const scopePath = fs.realpathSync(scope);
  let files = 0;
  let writes = 0;

  function sdkWriteMember(call) {
    const access = call.expression;
    let member;
    if (ts.isPropertyAccessExpression(access)) {
      member = access.name;
    } else if (ts.isElementAccessExpression(access) && ts.isStringLiteralLike(access.argumentExpression)) {
      member = access.argumentExpression;
    }
    if (!member || !sdkWrites.has(member.text)) return;
    const declaration = checker.getResolvedSignature(call)?.declaration;
    const owner = declaration?.getSourceFile().fileName.split(path.sep).join('/');
    if (owner && /\/node_modules\/@supabase\/(?:supabase-js|postgrest-js)\//.test(owner)) return member;
  }

  // An annotation or assertion cannot remove extra runtime properties.
  function inspectValue(node, report) {
    if (!node) return report('unbounded-input');
    if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) ||
        ts.isTypeAssertionExpression(node) || ts.isSatisfiesExpression?.(node) ||
        ts.isNonNullExpression(node)) return inspectValue(node.expression, report);
    if (ts.isArrayLiteralExpression(node)) {
      for (const item of node.elements) inspectValue(item, report);
    } else if (ts.isObjectLiteralExpression(node)) {
      for (const property of node.properties) {
        if (ts.isSpreadAssignment(property)) {
          inspectValue(property.expression, report);
          continue;
        }
        const key = ts.isComputedPropertyName(property.name) ? property.name.expression : property.name;
        if (ts.isStringLiteralLike(key) || (key === property.name && ts.isIdentifier(key))) {
          if (fields.includes(key.text)) report('protected-field', key.text);
        } else {
          report('unbounded-input');
        }
      }
    } else {
      report('unbounded-input');
    }
  }

  for (const file of program.getSourceFiles()) {
    const filename = file.fileName;
    if (file.isDeclarationFile || program.isSourceFileFromExternalLibrary(file)) continue;
    const real = fs.realpathSync(filename);
    if (real !== scopePath && !real.startsWith(scopePath + path.sep)) continue;
    if (file.parseDiagnostics.length) throw new Error('Cannot parse ' + path.relative(root, filename));
    files++;
    function visit(node) {
      const member = ts.isCallExpression(node) && sdkWriteMember(node);
      if (member) {
        writes++;
        const reasons = new Map();
        inspectValue(node.arguments[0], (reason, field = '') => {
          reasons.set(reason + ':' + field, {reason, field});
        });
        for (const reason of reasons.values()) {
          findings.push({
            path: path.relative(root, filename).split(path.sep).join('/'),
            line: file.getLineAndCharacterOfPosition(member.getStart(file)).line + 1,
            operation: member.text,
            ...reason,
          });
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(file);
  }
  return {files, writes, findings};
}

const [output, scope, ...fields] = process.argv.slice(2);
fs.writeFileSync(output, JSON.stringify(scan(process.cwd(), scope, fields)));
