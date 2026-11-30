// Parse the supplied snapshot with the compiler installed closest to the source file.
const fs = require('node:fs');
const {createRequire} = require('node:module');

function qualify(parent, name) {
  return parent.name ? parent.name + '.' + name : name;
}

function statementWalker(ts, file, {line, code, expression, entry, callable}) {
  return function walk(parent, node, depth) {
    const step = (text, at = node) => parent.steps.push([line(at), depth, text]);
    if (ts.isBlock(node) || ts.isSourceFile(node)) {
      for (const child of node.statements) walk(parent, child, depth);
    } else if (ts.isFunctionDeclaration(node)) {
      callable(parent, node.name?.text || 'default', node, node);
    } else if (ts.isClassDeclaration(node) || ts.isInterfaceDeclaration(node)) {
      const name = qualify(parent, node.name?.text || 'default');
      const item = entry(name, ts.isClassDeclaration(node) ? 'Class' : 'Interface', node);
      for (const member of node.members) walk(item, member, 0);
    } else if (ts.isMethodDeclaration(node) || ts.isConstructorDeclaration(node) ||
               ts.isGetAccessorDeclaration(node) || ts.isSetAccessorDeclaration(node) || ts.isMethodSignature(node)) {
      let name = node.name?.getText(file) || 'constructor';
      if (ts.isGetAccessorDeclaration(node)) name = 'get ' + name;
      if (ts.isSetAccessorDeclaration(node)) name = 'set ' + name;
      callable(parent, name, node, node);
    } else if (ts.isVariableStatement(node)) {
      for (const decl of node.declarationList.declarations) {
        const name = decl.name.getText(file);
        const value = decl.initializer;
        if (value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value))) {
          const declaration = node.declarationList.declarations.length === 1 ? node : decl;
          callable(parent, name, value, declaration);
        } else {
          step(value ? 'Set ' + code(decl.name) + ' to ' + expression(value) + '.' : 'Declare ' + code(decl.name) + '.', decl);
        }
      }
    } else if (ts.isPropertyDeclaration(node) && node.initializer &&
               (ts.isArrowFunction(node.initializer) || ts.isFunctionExpression(node.initializer))) {
      callable(parent, node.name.getText(file), node.initializer, node);
    } else if (ts.isExportAssignment(node) &&
               (ts.isArrowFunction(node.expression) || ts.isFunctionExpression(node.expression))) {
      callable(parent, 'default', node.expression, node);
    } else if (ts.isIfStatement(node)) {
      step('If ' + expression(node.expression));
      walk(parent, node.thenStatement, depth + 1);
      if (node.elseStatement) {
        step('Otherwise', node.elseStatement);
        walk(parent, node.elseStatement, depth + 1);
      }
    } else if (ts.isForOfStatement(node) || ts.isForInStatement(node)) {
      const values = ts.isForOfStatement(node) ? ' in ' : ' among the keys of ';
      const binding = ts.isVariableDeclarationList(node.initializer) ? node.initializer.declarations[0].name : node.initializer;
      step('For each ' + code(binding) + values + code(node.expression));
      walk(parent, node.statement, depth + 1);
    } else if (ts.isWhileStatement(node)) {
      step('While ' + expression(node.expression));
      walk(parent, node.statement, depth + 1);
    } else if (ts.isTryStatement(node)) {
      step('Try the following');
      walk(parent, node.tryBlock, depth + 1);
      if (node.catchClause) {
        const binding = node.catchClause.variableDeclaration;
        step(binding ? 'On an exception, bind it to ' + code(binding.name) : 'On an exception', node.catchClause);
        walk(parent, node.catchClause.block, depth + 1);
      }
      if (node.finallyBlock) {
        step('Finally', node.finallyBlock);
        walk(parent, node.finallyBlock, depth + 1);
      }
    } else if (ts.isReturnStatement(node)) {
      step(node.expression ? 'Return ' + expression(node.expression) + '.' : 'Return undefined.');
    } else if (ts.isThrowStatement(node)) {
      step('Throw ' + code(node.expression) + '.');
    } else if (ts.isExpressionStatement(node) && ts.isAwaitExpression(node.expression)) {
      step('Wait for ' + code(node.expression.expression) + '.');
    } else if (ts.isExpressionStatement(node) && ts.isBinaryExpression(node.expression) &&
               node.expression.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
               (ts.isPropertyAccessExpression(node.expression.left) || ts.isElementAccessExpression(node.expression.left))) {
      step('Store ' + expression(node.expression.right) + ' in ' + code(node.expression.left) + '.');
    } else if (ts.isExpressionStatement(node) && ts.isCallExpression(node.expression)) {
      step('Call ' + code(node.expression) + '.');
    } else if (ts.isImportDeclaration(node)) {
      const bindings = node.importClause;
      step(bindings ? 'Import ' + code(bindings) + ' from ' + code(node.moduleSpecifier) + '.'
                    : 'Load ' + code(node.moduleSpecifier) + '.');
    } else if (ts.isTypeAliasDeclaration(node)) {
      const name = qualify(parent, node.name.text);
      const item = entry(name, 'Type', node);
      item.steps.push([line(node.type), 0, 'Represents ' + code(node.type) + '.']);
    } else {
      step(code(node));
    }
  };
}

function entries(ts, filename, source, requestedExcerpt) {
  const file = ts.createSourceFile(filename, source, ts.ScriptTarget.Latest, true);
  const line = node => file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
  for (const diagnostic of file.parseDiagnostics) {
    const at = file.getLineAndCharacterOfPosition(diagnostic.start).line + 1;
    throw new Error(filename + ':' + at + ': ' + ts.flattenDiagnosticMessageText(diagnostic.messageText, ' '));
  }
  if (requestedExcerpt === '--test-examples') return testExamples(ts, file);
  const code = node => '`' + node.getText(file) + '`';
  const comparisons = new Map([
    ['<', 'is less than'], ['<=', 'is at most'], ['>', 'is greater than'], ['>=', 'is at least'],
    ['===', 'strictly equals'], ['!==', 'is strictly unequal to'],
  ]);
  function expression(node) {
    if (ts.isBinaryExpression(node)) {
      const operator = comparisons.get(node.operatorToken.getText(file));
      if (operator) return code(node.left) + ' ' + operator + ' ' + code(node.right);
    }
    if (ts.isConditionalExpression(node)) {
      return code(node.whenTrue) + ' if ' + expression(node.condition) + ', otherwise ' + code(node.whenFalse);
    }
    return code(node);
  }

  const bindings = new Map();
  for (const statement of file.statements) {
    if (ts.isFunctionDeclaration(statement) && statement.name) bindings.set(statement.name.text, ['', statement.name.text]);
    if (!ts.isImportDeclaration(statement)) continue;
    const names = statement.importClause?.namedBindings;
    if (names && ts.isNamedImports(names)) {
      for (const item of names.elements) bindings.set(item.name.text, [statement.moduleSpecifier.text, (item.propertyName || item.name).text]);
    }
  }
  const result = [];
  function entry(name, kind, node, docsNode = node) {
    const doc = (docsNode.jsDoc || []).map(doc => ts.getTextOfJSDocComment(doc.comment)).filter(Boolean).join('\n');
    const offset = docsNode.getStart(file, true);
    const start = file.getLineAndCharacterOfPosition(offset).line + 1;
    const end = file.getLineAndCharacterOfPosition(node.end).line + 1;
    const item = {name, kind, start, end, doc, steps: []};
    if (name === requestedExcerpt) item.excerpt = source.slice(offset, node.end);
    result.push(item);
    return item;
  }
  function callable(parent, name, fn, docsNode) {
    const qualified = qualify(parent, name);
    const item = entry(qualified, 'Function', fn, docsNode);
    item.inputs = fn.parameters.map(param => param.name.getText(file));
    item.calls = [];
    const candidates = [];
    const shadowed = new Set(item.inputs);
    if (fn.body && ts.isBlock(fn.body)) {
      for (const stmt of fn.body.statements) {
        if (ts.isReturnStatement(stmt) || ts.isExpressionStatement(stmt)) candidates.push(stmt.expression);
        if (ts.isVariableStatement(stmt)) {
          for (const decl of stmt.declarationList.declarations) {
            shadowed.add(decl.name.getText(file));
            candidates.push(decl.initializer);
          }
        }
      }
    } else candidates.push(fn.body);
    for (let value of candidates) {
      if (value && ts.isAwaitExpression(value)) value = value.expression;
      if (value && ts.isCallExpression(value) && ts.isIdentifier(value.expression) && !shadowed.has(value.expression.text)) {
        const target = bindings.get(value.expression.text);
        if (target) item.calls.push(target);
      }
    }
    if (fn.body && ts.isBlock(fn.body)) walk(item, fn.body, 0);
    else if (fn.body) item.steps.push([line(fn.body), 0, 'Return ' + expression(fn.body) + '.']);
  }

  const walk = statementWalker(ts, file, {line, code, expression, entry, callable});
  const module = entry('', 'Module', file);
  walk(module, file, 0);
  module.name = '<module>';
  module.start = 1;
  return result;
}

// Recognize literal input/output examples inside ordinary Jest or Vitest test bodies.
function testExamples(ts, file) {
  const imports = new Map();
  for (const stmt of file.statements) {
    if (!ts.isImportDeclaration(stmt)) continue;
    const module = stmt.moduleSpecifier.text;
    const bindings = stmt.importClause?.namedBindings;
    if (bindings && ts.isNamedImports(bindings)) {
      for (const item of bindings.elements) {
        imports.set(item.name.text, {module, symbol:(item.propertyName || item.name).text});
      }
    }
  }
  const literal = node => ts.isStringLiteralLike(node) || ts.isNumericLiteral(node) ||
    [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword, ts.SyntaxKind.NullKeyword].includes(node.kind) ||
    (ts.isArrayLiteralExpression(node) && node.elements.every(literal));
  const rows = [];
  function visit(node) {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) &&
        ['it', 'test'].includes(node.expression.text) && node.arguments.length >= 2) {
      const [label, fn] = node.arguments;
      if (!ts.isStringLiteralLike(label) || !fn.body || !ts.isBlock(fn.body)) return;
      for (const stmt of fn.body.statements) {
        const check = ts.isExpressionStatement(stmt) && stmt.expression;
        if (!check || !ts.isCallExpression(check) || check.arguments.length !== 1 || !literal(check.arguments[0])) continue;
        const matcher = check.expression;
        if (!ts.isPropertyAccessExpression(matcher) || !['toBe','toEqual','toStrictEqual'].includes(matcher.name.text)) continue;
        const expect = matcher.expression;
        if (!ts.isCallExpression(expect) || !ts.isIdentifier(expect.expression) || expect.expression.text !== 'expect') continue;
        const call = expect.arguments[0];
        if (!call || !ts.isCallExpression(call) || !ts.isIdentifier(call.expression) || !call.arguments.every(literal)) continue;
        const target = imports.get(call.expression.text);
        if (target) rows.push({...target, call:call.getText(file), expected:check.arguments[0].getText(file),
          test:label.text, line:file.getLineAndCharacterOfPosition(stmt.getStart(file)).line + 1});
      }
      return;
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
  return rows;
}

const filename = process.argv[2];
try {
  let compiler;
  try {
    compiler = createRequire(filename).resolve('typescript');
  } catch {
    throw new Error('JavaScript and TypeScript walkthroughs require the typescript package installed in this project.');
  }
  const source = new TextDecoder('utf-8', {fatal: true}).decode(fs.readFileSync(0));
  process.stdout.write(JSON.stringify(entries(require(compiler), filename, source, process.argv[3])));
} catch (error) {
  process.stderr.write(error.message + '\n');
  process.exitCode = 1;
}
