// Use the project's compiler so its tsconfig, path aliases and extensions apply.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');

// Use the original export name so a local alias or specifier spelling can change.
function selectors(ts, node) {
  const result = [];
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
    const clause = node.importClause || node;
    if (node.importClause?.name) result.push(clause.isTypeOnly ? 'type:default' : 'value:default');
    const bindings = clause.namedBindings || node.exportClause;
    for (const element of bindings?.elements || []) {
      const name = (element.propertyName || element.name).text;
      result.push((clause.isTypeOnly || element.isTypeOnly ? 'type:' : 'value:') + name);
    }
    if ((bindings && !bindings.elements) || (ts.isExportDeclaration(node) && !bindings)) {
      result.push(clause.isTypeOnly ? 'type-namespace' : 'namespace');
    }
    return result.length ? result : ['side-effect'];
  }
  if (ts.isImportTypeNode(node)) return ['type-query:' + (node.qualifier?.getText() || '*')];
  if (ts.isExternalModuleReference(node)) return ['require'];
  return [node.expression.kind === ts.SyntaxKind.ImportKeyword ? 'dynamic' : 'require'];
}

function enclosingScope(ts, node) {
  const names = [];
  for (let p = node.parent; p; p = p.parent) {
    if (ts.isFunctionLike(p) || ts.isClassLike(p)) {
      const name = p.name || (p.parent?.initializer === p && p.parent.name);
      names.push(name ? name.getText() : ts.isConstructorDeclaration(p) ? 'constructor' : '<anonymous>');
    }
  }
  return names.length ? names.reverse().join('.') : '<module>';
}

function scan(root, source, denied) {
  const ts = createRequire(path.join(root, 'package.json'))('typescript');
  const configPath = path.join(root, 'tsconfig.json');
  const {config, error} = ts.readConfigFile(configPath, ts.sys.readFile);
  const format = d => ts.flattenDiagnosticMessageText(d.messageText, '\n');
  if (error) throw new Error(format(error));
  const parsed = ts.parseJsonConfigFileContent(config, ts.sys, root, undefined, configPath);
  if (parsed.errors.length) throw new Error(parsed.errors.map(format).join('\n'));
  const aliases = Object.keys(parsed.options.paths || {});
  function isAlias(specifier) {
    return aliases.some(pattern => {
      const star = pattern.indexOf('*');
      if (star < 0) return pattern === specifier;
      return specifier.startsWith(pattern.slice(0, star)) && specifier.endsWith(pattern.slice(star + 1));
    });
  }
  const within = (file, dir) => file === dir || file.startsWith(dir + path.sep);
  function resolveLocalAsset(spec, file) {
    const ext = path.extname(spec);
    if (!['.css', '.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif'].includes(ext)) return;
    // Let TS expand paths/extends and select the matching alias. A probe for
    // icon.d.svg.ts can resolve the real icon.svg in a bundler project.
    const suffix = '.d' + ext + '.ts';
    const assets = new Map();
    const host = {...ts.sys, fileExists(probe) {
      if (probe.endsWith(suffix)) {
        const asset = probe.slice(0, -suffix.length) + ext;
        if (ts.sys.fileExists(asset)) {
          assets.set(probe, asset);
          return true;
        }
      }
      return ts.sys.fileExists(probe);
    }};
    const result = ts.resolveModuleName(spec, file, parsed.options, host).resolvedModule;
    return result && assets.get(result.resolvedFileName);
  }
  const files = parsed.fileNames.filter(file =>
    within(file, source) && /\.(?:[cm]?[jt]s|[jt]sx)$/i.test(file));
  if (!files.length) throw new Error('tsconfig includes no files under ' + source);
  const relative = file => path.relative(root, file).split(path.sep).join('/');
  const findings = [];
  for (const file of files) {
    const tree = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
    if (tree.parseDiagnostics.length) throw new Error(file + ': ' + format(tree.parseDiagnostics[0]));
    function visit(node) {
      let literal;
      if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
        literal = node.moduleSpecifier;
      } else if (ts.isExternalModuleReference(node)) {
        literal = node.expression;
      } else if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) {
        literal = node.argument.literal;
      } else if (ts.isCallExpression(node) && (node.expression.kind === ts.SyntaxKind.ImportKeyword ||
                 (ts.isIdentifier(node.expression) && node.expression.text === 'require'))) {
        literal = node.arguments[0];
      }
      if (literal && ts.isStringLiteralLike(literal)) {
        const spec = literal.text;
        const resolved = ts.resolveModuleName(spec, file, parsed.options, ts.sys).resolvedModule;
        let targetFile = resolved?.resolvedFileName;
        if (!targetFile && (spec.startsWith('.') || isAlias(spec))) {
          targetFile = resolveLocalAsset(spec, file);
          if (!targetFile) throw new Error(file + ': unresolved local import ' + spec);
        }
        if (targetFile && denied.some(dir => within(path.resolve(targetFile), dir))) {
          const line = tree.getLineAndCharacterOfPosition(literal.getStart(tree)).line + 1;
          const target = relative(path.resolve(targetFile));
          const scope = enclosingScope(ts, node);
          for (const selector of selectors(ts, node)) {
            findings.push({entry: {file: relative(file), scope, dependency: target + '#' + selector}, line});
          }
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(tree);
  }
  return {files: files.map(relative).sort(), findings};
}

const [report, source, ...denied] = process.argv.slice(2);
let result;
try {
  result = scan(process.cwd(), source, denied);
} catch (error) {
  result = {status: 'error', detail: error.message};
}
fs.writeFileSync(report, JSON.stringify(result));
