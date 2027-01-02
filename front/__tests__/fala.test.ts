import { porExtenso } from '../src/fala';

// Regra 8 de design/escrita/voz.md: o Ouvir lê por extenso.
test.each([
  ['R$ 6.000,00. Sorriso/MT para Santos/SP.', '6 mil reais. Sorriso, Mato Grosso para Santos, São Paulo.'],
  ['R$ 4.250,50', '4.250 reais e 50 centavos'],
  ['R$\u00a01,00', '1 real'],
  ['30 t de ração.', '30 toneladas de ração.'],
  ['1 t', '1 tonelada'],
  ['Faltam 42 km em linha reta.', 'Faltam 42 quilômetros em linha reta.'],
  ['Até 30/12/2026 14:00.', 'Até 30 de dezembro, às 14 horas.'],
  ['Até 01/01/2027 08:30.', 'Até 1 de janeiro, às 8 horas e 30.'],
  ['Chegada às 13:00.', 'Chegada às 13 horas.'],
  ['Venceu em 12/01/2026.', 'Venceu em 12 de janeiro.'],
  ['CIOT do MDF-e. 24/7', 'CIOT do MDF-e. 24/7'],
])('%s', (escrito, falado) => expect(porExtenso(escrito)).toBe(falado));
