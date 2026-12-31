import { dinheiro, emNumero, noCampo } from '../src/dinheiro';
import { doAjuste } from '../src/divisao';
import { lerParcelas } from '../src/nota/campos';

it.each([
  ['1.500', '1500'], ['30.000', '30000'], ['1500,50', '1500.50'], ['1.500,50', '1500.50'], ['1.234.567,8', '1234567.8'], [' 1500 ', '1500'], ['1500.50', '1500.50'], ['0.125', '0.125'], ['', ''],
])('%s digitado vai como %s', (digitado, servidor) => {
  expect(dinheiro(digitado)).toBe(servidor);
});

it.each([
  ['4500', 4500], ['4.500', 4500], ['4.500,00', 4500], ['4500,5', 4500.5], ['4500,', 4500], ['R$ 4.500,00', 4500], ['R$\u00a04.500,00', 4500], ['4 500,00', 4500], ['4,500.00', 4500],
  ['1,234,567.89', 1234567.89], ['12.000 kg', 12000], ['0,75', 0.75], ['a combinar', 0], ['', 0], [undefined, 0], [null, 0], [12.345, 12.345],
])('%s vale %s', (digitado, valor) => {
  expect(emNumero(digitado)).toBe(valor);
});

it.each([12.345, 1500.5, 30000])('o número do servidor volta igual: %s', (n) => {
  expect(emNumero(noCampo(n))).toBe(n);
});

it('as parcelas também entendem o ponto de milhar e o R$ colado', () => {
  expect(lerParcelas('2027-01-04 4.200,50\n2027-02-04 1.500\n2027-03-04 R$ 1.500,00')).toEqual([
    { vencimento: '2027-01-04', valor: 4200.5 }, { vencimento: '2027-02-04', valor: 1500 }, { vencimento: '2027-03-04', valor: 1500 },
  ]);
});

it('o ajuste da divisão também entende o ponto de milhar', () => {
  const linha = { coleta: 1, entrega: 2 } as Parameters<typeof doAjuste>[0][number];
  expect(doAjuste([linha], { '1:2': { valor: '1.500', ajuste_motivo: 'Combinado' } })).toEqual([{ coleta: 1, entrega: 2, valor: '1500', ajuste_motivo: 'Combinado' }]);
});
