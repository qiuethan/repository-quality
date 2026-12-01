// Parse the supplied snapshot with the compiler installed closest to the source file.
const fs = require('node:fs');
const {createRequire} = require('node:module');

function qualify(parent, name) {
  return parent.name ? parent.name + '.' + name : name;
}

function declarationVisitors(ts, file, {code, expression, entry, callable}, walk, line) {
  const kind = ts.SyntaxKind;
  const isFunctionValue = value => value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value));
  function container(parent, node) {
    const name = qualify(parent, node.name?.text || 'default');
    const item = entry(name, ts.isClassDeclaration(node) ? 'Class' : 'Interface', node);
    for (const member of node.members) walk(item, member, 0);
  }
  function method(parent, node) {
    let name = node.name?.getText(file) || 'constructor';
    if (ts.isGetAccessorDeclaration(node)) name = 'get ' + name;
    if (ts.isSetAccessorDeclaration(node)) name = 'set ' + name;
    callable(parent, name, node, node);
  }
  function variables(parent, node, depth, step) {
    for (const decl of node.declarationList.declarations) {
      const name = decl.name.getText(file);
      const value = decl.initializer;
      if (isFunctionValue(value)) {
        const declaration = node.declarationList.declarations.length === 1 ? node : decl;
        callable(parent, name, value, declaration);
      } else {
        step(value ? 'Set ' + code(decl.name) + ' to ' + expression(value) + '.' : 'Declare ' + code(decl.name) + '.', decl);
      }
    }
  }
  function typeAlias(parent, node) {
    const name = qualify(parent, node.name.text);
    const item = entry(name, 'Type', node);
    item.steps.push([line(node.type), 0, 'Represents ' + code(node.type) + '.']);
  }
  function property(parent, node, depth, step) {
    if (isFunctionValue(node.initializer)) callable(parent, node.name.getText(file), node.initializer, node);
    else step(code(node));
  }
  function exportValue(parent, node, depth, step) {
    if (isFunctionValue(node.expression)) callable(parent, 'default', node.expression, node);
    else step(code(node));
  }
  return {
    [kind.ClassDeclaration]: container, [kind.InterfaceDeclaration]: container,
    [kind.MethodDeclaration]: method, [kind.MethodSignature]: method, [kind.Constructor]: method,
    [kind.GetAccessor]: method, [kind.SetAccessor]: method, [kind.PropertyDeclaration]: property,
    [kind.ExportAssignment]: exportValue, [kind.VariableStatement]: variables, [kind.TypeAliasDeclaration]: typeAlias,
    [kind.FunctionDeclaration]: (parent, node) => callable(parent, node.name?.text || 'default', node, node),
  };
}

function controlVisitors(ts, {code, expression}, walk) {
  const kind = ts.SyntaxKind;
  function conditional(parent, node, depth, step) {
    step('If ' + expression(node.expression));
    walk(parent, node.thenStatement, depth + 1);
    if (node.elseStatement) {
      step('Otherwise', node.elseStatement);
      walk(parent, node.elseStatement, depth + 1);
    }
  }
  function forLoop(parent, node, depth, step) {
    const values = ts.isForOfStatement(node) ? ' in ' : ' among the keys of ';
    const binding = ts.isVariableDeclarationList(node.initializer) ? node.initializer.declarations[0].name : node.initializer;
    step('For each ' + code(binding) + values + code(node.expression));
    walk(parent, node.statement, depth + 1);
  }
  function whileLoop(parent, node, depth, step) {
    step('While ' + expression(node.expression));
    walk(parent, node.statement, depth + 1);
  }
  function tryBlock(parent, node, depth, step) {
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
  }
  function statements(parent, node, depth) {
    for (const child of node.statements) walk(parent, child, depth);
  }
  return {
    [kind.SourceFile]: statements, [kind.Block]: statements, [kind.IfStatement]: conditional,
    [kind.ForOfStatement]: forLoop, [kind.ForInStatement]: forLoop, [kind.WhileStatement]: whileLoop,
    [kind.TryStatement]: tryBlock,
  };
}

function expressionStatement(ts, node, {code, expression}) {
  const value = node.expression;
  if (ts.isAwaitExpression(value)) return 'Wait for ' + code(value.expression) + '.';
  if (ts.isBinaryExpression(value) && value.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
      (ts.isPropertyAccessExpression(value.left) || ts.isElementAccessExpression(value.left))) {
    return 'Store ' + expression(value.right) + ' in ' + code(value.left) + '.';
  }
  if (ts.isCallExpression(value)) return 'Call ' + code(value) + '.';
  return code(node);
}

function statementWalker(ts, file, context) {
  const {line, code, expression} = context;
  function walk(parent, node, depth) {
    const step = (text, at = node) => parent.steps.push([line(at), depth, text]);
    const visit = visitors[node.kind];
    if (visit) visit(parent, node, depth, step);
    else step(code(node));
  }
  const kind = ts.SyntaxKind;
  const visitors = {
    ...controlVisitors(ts, context, walk),
    ...declarationVisitors(ts, file, context, walk, line),
    [kind.ReturnStatement]: (parent, node, depth, step) => step(node.expression ? 'Return ' + expression(node.expression) + '.' : 'Return undefined.'),
    [kind.ThrowStatement]: (parent, node, depth, step) => step('Throw ' + code(node.expression) + '.'),
    [kind.ExpressionStatement]: (parent, node, depth, step) => step(expressionStatement(ts, node, context)),
    [kind.ImportDeclaration]: (parent, node, depth, step) => {
      const names = node.importClause;
      step(names ? 'Import ' + code(names) + ' from ' + code(node.moduleSpecifier) + '.' : 'Load ' + code(node.moduleSpecifier) + '.');
    },
  };
  return walk;
}

function bindFunctionValues(ts, statement, bindings) {
  for (const decl of statement.declarationList.declarations) {
    const value = decl.initializer;
    if (ts.isIdentifier(decl.name) && value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value))) {
      bindings.set(decl.name.text, ['', decl.name.text]);
    }
  }
}

function moduleBindings(ts, file) {
  const bindings = new Map();
  for (const statement of file.statements) {
    if (ts.isFunctionDeclaration(statement) && statement.name) bindings.set(statement.name.text, ['', statement.name.text]);
    if (ts.isVariableStatement(statement)) bindFunctionValues(ts, statement, bindings);
    if (!ts.isImportDeclaration(statement)) continue;
    const names = statement.importClause?.namedBindings;
    if (names && ts.isNamedImports(names)) {
      for (const item of names.elements) bindings.set(item.name.text, [statement.moduleSpecifier.text, (item.propertyName || item.name).text]);
    }
  }
  return bindings;
}

function bindingNames(ts, name, names) {
  if (ts.isIdentifier(name)) names.add(name.text);
  else for (const element of name.elements || []) {
    if (element.name) bindingNames(ts, element.name, names);
  }
}

function directCalls(ts, fn, bindings) {
  const names = [];
  const shadowed = new Set();
  for (const param of fn.parameters) bindingNames(ts, param.name, shadowed);
  function visit(node) {
    if (ts.isFunctionLike(node) || ts.isClassLike(node)) {
      if (node.name && (ts.isFunctionDeclaration(node) || ts.isClassDeclaration(node))) shadowed.add(node.name.text);
      return;
    }
    if (ts.isVariableDeclaration(node)) bindingNames(ts, node.name, shadowed);
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)) names.push(node.expression.text);
    ts.forEachChild(node, visit);
  }
  if (fn.body) visit(fn.body);
  return names.filter(name => bindings.has(name) && !shadowed.has(name)).map(name => bindings.get(name));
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

  const bindings = moduleBindings(ts, file);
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
    item.calls = directCalls(ts, fn, bindings);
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
function expectedCall(ts, matcher, literal) {
  if (!ts.isPropertyAccessExpression(matcher) || !['toBe','toEqual','toStrictEqual'].includes(matcher.name.text)) return null;
  const expect = matcher.expression;
  if (!ts.isCallExpression(expect) || !ts.isIdentifier(expect.expression) || expect.expression.text !== 'expect') return null;
  const call = expect.arguments[0];
  if (!call || !ts.isCallExpression(call) || !ts.isIdentifier(call.expression) || !call.arguments.every(literal)) return null;
  return call;
}

function exampleAssertion(ts, file, stmt, literal, imports, test) {
  const check = ts.isExpressionStatement(stmt) && stmt.expression;
  if (!check || !ts.isCallExpression(check) || check.arguments.length !== 1 || !literal(check.arguments[0])) return null;
  const call = expectedCall(ts, check.expression, literal);
  if (!call) return null;
  const target = imports.get(call.expression.text);
  if (!target) return null;
  return {...target, call:call.getText(file), expected:check.arguments[0].getText(file),
    test, line:file.getLineAndCharacterOfPosition(stmt.getStart(file)).line + 1};
}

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
        const example = exampleAssertion(ts, file, stmt, literal, imports, label.text);
        if (example) rows.push(example);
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
