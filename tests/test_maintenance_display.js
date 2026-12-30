const test = require('node:test');
const assert = require('node:assert/strict');
const {normalizeRemainingLifeItems} = require('../web/maintenance_display.js');

test('preserva cada consumível de manutenção com vida restante própria', () => {
  const items = [
    {label: 'Drum Unit*', value: '77%', percentage: 77},
    {label: 'Fuser Unit', value: '131264 Page(s)', percentage: 66, dataType: 'life_remaining'},
    {label: 'Laser Unit', value: '131264 Page(s)', percentage: 66, dataType: 'life_remaining'},
    {label: 'Paper Feeding Kit MP', value: '50000 Page(s)', percentage: 100, dataType: 'life_remaining'},
    {label: 'Paper Feeding Kit 1', value: '137817 Page(s)', percentage: 69, dataType: 'life_remaining'},
    {label: 'Toner**', value: '10%', percentage: 10},
  ];
  const result = normalizeRemainingLifeItems(items, item => item.percentage ?? null);
  assert.deepEqual(result.map(item => item.label), items.map(item => item.label));
  assert.deepEqual(result.map(item => item.percentage), [77, 66, 66, 100, 69, 10]);
  assert.equal(result[0].percentage, 77);
});

test('mescla a linha antiga isolada de vida restante com o consumível anterior', () => {
  const result = normalizeRemainingLifeItems([
    {label: 'Fuser Unit', value: '131264 Page(s)'},
    {label: 'Life Remaining', value: '(66%)'},
  ], item => /66/.test(item.value) ? 66 : null);
  assert.equal(result.length, 1);
  assert.equal(result[0].label, 'Fuser Unit');
  assert.equal(result[0].percentage, 66);
});

const display = require('../web/maintenance_display.js');

test('tradução, percentual, cor e status compartilhados', () => {
  assert.equal(display.translateMaintenanceText('Drum Unit'),
               'Unidade de tambor/Cilindro');
  assert.equal(display.translateMaintenanceText('Page Counter'),
               'Contador de páginas');
  assert.equal(display.getItemPercentage({value: '66%'}), 66);
  assert.equal(display.getItemPercentage({percentage: 120}), 100);
  assert.equal(display.getItemPercentage({value: 'sem dado'}), null);
  assert.equal(display.consumableColor({type: 'drum'}), '#2878b5');
  assert.equal(display.consumableColor({type: 'toner', color: 'cyan'}),
               '#1597c9');
  assert.equal(display.consumableColor('Unidade do fusor'), '#e67e22');
  assert.equal(display.statusText('online'), 'Saudável');
  assert.equal(display.statusText('offline'), 'Offline');
  assert.equal(display.statusText('critico'), 'Crítico');
  assert.equal(display.statusText('error'), 'Erro');
});

test('abrir página da impressora só aceita http/https com host', () => {
  const opened = [];
  const previousWindow = global.window;
  const previousLocation = global.location;
  global.window = {open: url => opened.push(url)};
  global.location = {href: 'http://localhost/printer.html'};
  try {
    let error = '';
    assert.equal(display.openPrinterPage('', 'javascript:alert(1)',
                                         message => { error = message; }),
                 false);
    assert.match(error, /http\/https/);
    assert.equal(display.openPrinterPage('192.0.2.10', ''), true);
    assert.deepEqual(opened, ['http://192.0.2.10/']);
  } finally {
    global.window = previousWindow;
    global.location = previousLocation;
  }
});

test('nome do consumível e tradução de transferência', () => {
  assert.equal(display.consumableName({name: 'Black', type: 'toner', color: 'black'}, 1), 'Toner');
  assert.equal(display.consumableName({name: 'Black', type: 'toner', color: 'black'}, 4), 'Toner preto');
  assert.equal(display.consumableName({name: 'Cyan', type: 'toner', color: 'cyan'}, 4), 'Toner ciano');
  assert.equal(display.consumableName({name: 'Toner', type: 'toner', color: 'black'}, 1), 'Toner');
  assert.equal(display.consumableName({name: 'Drum Unit', type: 'drum'}), 'Unidade de tambor/Cilindro');
  assert.equal(display.translateMaintenanceText('Transfer Belt Unit'), 'Correia de transferência');
  assert.equal(display.translateMaintenanceText('Transfer Unit'), 'Unidade de transferência');
  assert.equal(display.consumableColor({type: 'kit', name: 'Paper Feeding Kit MP'}), '#008f87');
});
