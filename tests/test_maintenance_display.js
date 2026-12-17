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
