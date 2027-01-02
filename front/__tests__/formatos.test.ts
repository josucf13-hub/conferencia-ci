import { emNumero } from '../src/dinheiro';
import { chave, documento, erroDoDocumento, limpar, mostrar, percentual, peso, placa, real, telefone, type Formato } from '../src/formatos';

/** Digita tecla por tecla, como a pessoa: o que aparece e o que fica guardado depois de cada uma. */
function digitar(formato: Formato, teclas: string, cru = '') {
  for (const t of teclas) cru = limpar(formato, mostrar(formato, cru) + t, cru).cru;
  return [mostrar(formato, cru), cru];
}
/** Tira o caractere antes da posição (Backspace) e devolve o que aparece e onde fica o cursor. */
function apagar(formato: Formato, cru: string, cursor: number) {
  const antes = mostrar(formato, cru);
  const novo = limpar(formato, antes.slice(0, cursor - 1) + antes.slice(cursor), cru, { cursor: cursor - 1 });
  return [mostrar(formato, novo.cru), novo.cursor];
}
const colar = (formato: Formato, texto: string, cru = '') => {
  const novo = limpar(formato, texto, cru).cru;
  return [mostrar(formato, novo), novo];
};

it.each<[Formato, string, string, string]>([
  ['cpf', '52998224725', '529.982.247-25', '52998224725'],
  ['cpf', '5299822', '529.982.2', '5299822'],
  ['cpf', '529982247259', '529.982.247-25', '52998224725'], // o que passa do tamanho não entra
  ['cnpj', '11222333000181', '11.222.333/0001-81', '11222333000181'],
  ['cnpj', '12abc34501de35', '12.ABC.345/01DE-35', '12ABC34501DE35'], // com letras (NT Conjunta 2025.001)
  ['documento', '52998224725', '529.982.247-25', '52998224725'],
  ['documento', '112223330001', '11.222.333/0001', '112223330001'], // no 12º vira CNPJ
  ['documento', '12ab', '12.AB', '12AB'],
  ['celular', '61999990002', '(61) 99999-0002', '61999990002'],
  ['celular', '6133334444', '(61) 3333-4444', '6133334444'],
  ['cep', '74000000', '74000-000', '74000000'],
  ['placa', 'abc1234', 'ABC-1234', 'ABC1234'],
  ['placa', 'abc1d23', 'ABC1D23', 'ABC1D23'],
  ['chave', '52261211222333', '5226 1211 2223 33', '52261211222333'],
  ['data_hora', '301220260800', '30/12/2026 08:00', '30/12/2026 08:00'],
])('digitar %s %s mostra %s', (formato, teclas, tela, cru) => {
  expect(digitar(formato, teclas)).toEqual([tela, cru]);
});

it.each<[Formato, string, string]>([
  ['cpf', '529.982.247-25', '52998224725'], ['cpf', ' 529 982 247 25 ', '52998224725'], ['cpf', '52998224725', '52998224725'],
  ['documento', '11.222.333/0001-81', '11222333000181'], ['celular', '+55 (61) 99999-0002', '61999990002'], ['celular', '5561999990002', '61999990002'],
  ['cep', '74.000-000', '74000000'], ['placa', 'abc-1234', 'ABC1234'], ['data_hora', '30/12/2026 08:00', '30/12/2026 08:00'],
])('colar em %s: %s', (formato, texto, cru) => {
  expect(colar(formato, texto)[1]).toBe(cru);
});

it('chaves: 4 em 4, uma por linha, e as coladas juntas se separam', () => {
  const [a, b] = ['1'.repeat(44), '2'.repeat(44)];
  expect(mostrar('chaves', `${a}\n${b}`)).toBe(`${Array(11).fill('1111').join(' ')}\n${Array(11).fill('2222').join(' ')}`);
  expect(colar('chaves', `${a} ${b}`)[1]).toBe(`${a}\n${b}`);
  expect(digitar('chaves', `${a}\n2`)[1]).toBe(`${a}\n2`);
});

describe('dinheiro e peso', () => {
  it.each([
    ['4500', '4.500', 4500], ['4500,5', '4.500,5', 4500.5], ['4500,50', '4.500,50', 4500.5], ['1234567,89', '1.234.567,89', 1234567.89],
    ['8.500', '8.500', 8500], ['1.500.000', '1.500.000', 1500000], // o ponto digitado é de milhar
    ['4500.50', '4.500,50', 4500.5], // teclado sem vírgula
    ['0,75', '0,75', 0.75], ['007', '7', 7], ['4500,509', '4.500,50', 4500.5], ['45a00', '4.500', 4500],
  ])('digitar %s mostra %s', (teclas, tela, valor) => {
    const [visto, cru] = digitar('dinheiro', teclas);
    expect([visto, emNumero(cru)]).toEqual([tela, valor]);
  });

  it.each([['R$ 4.500,00', 4500], ['4500.50', 4500.5], ['8.500', 8500], ['1,234.56', 1234.56], ['12 000 kg', 12000]])('colar %s', (texto, valor) => {
    expect(emNumero(colar('dinheiro', texto)[1])).toBe(valor);
    expect(emNumero(colar('dinheiro', texto, '4500')[1])).toBe(valor); // por cima do que havia
  });

  it('fora do campo o dinheiro mostra os centavos; o peso, só se tiver', () => {
    expect(mostrar('dinheiro', '4500', false)).toBe('4.500,00');
    expect(mostrar('dinheiro', '4500,5', false)).toBe('4.500,50');
    expect(mostrar('dinheiro', '', false)).toBe('');
    expect(mostrar('numero', '32000', false)).toBe('32.000');
    expect(mostrar('numero', '12,345', false)).toBe('12,345'); // três casas do servidor não viram doze mil
    expect(mostrar('numero', 9000, false)).toBe('9.000');
    expect(mostrar('percentual', '1,25', false)).toBe('1,25');
  });

  it('apagar um número do meio nunca vira centavo', () => {
    expect(apagar('dinheiro', '4500', 3)).toEqual(['400', 1]); // 4.5|00
    expect(apagar('dinheiro', '1234567', 9)).toEqual(['123.456', 7]);
    expect(apagar('dinheiro', '4500,50', 6)).toEqual(['4.500', 5]); // sem a vírgula, os centavos saem junto
  });
});

it('apagar no meio não joga o cursor para o fim, e apagar o ponto apaga o número antes dele', () => {
  expect(apagar('cpf', '52998224725', 6)).toEqual(['529.922.472-5', 5]); // 529.98|2 tira o 8
  expect(apagar('cpf', '52998224725', 4)).toEqual(['529.822.472-5', 2]);
});

it('mexer em qualquer lugar do número dá o mesmo que mexer nos algarismos sem ponto', () => {
  let semente = 7;
  const sorteio = (n: number) => (semente = (semente * 48271) % 2147483647) % n;
  for (let i = 0; i < 3000; i++) {
    const cru = String(1 + sorteio(9)) + String(sorteio(10 ** (1 + sorteio(8))));
    const [tela, onde, n] = [mostrar('dinheiro', cru), 0, String(sorteio(10))];
    const cursor = 1 + onde + sorteio(tela.length);
    const algarismos = tela.slice(0, cursor).replace(/\D/g, '').length;
    const posto = limpar('dinheiro', tela.slice(0, cursor) + n + tela.slice(cursor), cru, { cursor: cursor + 1 });
    expect(posto.cru).toBe(cru.slice(0, algarismos) + n + cru.slice(algarismos));
    expect(mostrar('dinheiro', posto.cru).slice(0, posto.cursor).replace(/\D/g, '')).toBe(cru.slice(0, algarismos) + n);
    const tirado = limpar('dinheiro', tela.slice(0, cursor - 1) + tela.slice(cursor), cru, { cursor: cursor - 1 });
    expect(tirado.cru).toBe((cru.slice(0, algarismos - 1) + cru.slice(algarismos)).replace(/^0+(?=\d)/, ''));
  }
});

it('apagar ou trocar um trecho selecionado nunca multiplica o valor', () => {
  const [tela, valor] = ['4.500,50', '4500,50'];
  for (let de = 0; de < tela.length; de++)
    for (let ate = de + 2; ate <= tela.length; ate++) // o trecho de um só é o Backspace, com a regra do ponto
      for (const posto of ['', '7']) {
        const { cru } = limpar('dinheiro', tela.slice(0, de) + posto + tela.slice(ate), valor, { cursor: de + posto.length });
        const semPonto = (t: string) => t.replace(/\./g, '');
        const virgulaSaiu = de <= 5 && ate > 5;
        const esperado = virgulaSaiu ? semPonto(tela.slice(0, de)) + posto : semPonto(tela.slice(0, de) + posto + tela.slice(ate)).slice(0, de > 5 ? 7 : undefined);
        expect([de, ate, posto, Number(cru.replace(',', '.'))]).toEqual([de, ate, posto, Number(esperado.replace(',', '.'))]);
      }
});

it('a primeira tecla no valor que mostra os centavos parte do que está na tela', () => {
  const muda = (texto: string, cursor = texto.length) => limpar('dinheiro', texto, '4500', { cursor, editando: false }).cru;
  expect(muda('')).toBe('');
  expect(muda('7')).toBe('7'); // selecionou tudo e digitou
  expect(muda('4.500,0')).toBe('4500,0');
  expect(muda('4.5001,00', 6)).toBe('45001,00');
  expect(muda('4.500,005')).toBe('4500,00'); // terceiro centavo não entra
  expect(muda('R$ 1.234,50')).toBe('1234,50'); // colou por cima
});

it('diz o que há de errado no documento', () => {
  expect(erroDoDocumento('cpf', '529982247')).toBe('Faltam 2 números no CPF.');
  expect(erroDoDocumento('cpf', '5299822472')).toBe('Falta 1 número no CPF.');
  expect(erroDoDocumento('cpf', '52998224726')).toBe('Confira o CPF: um dos números não bate.');
  expect(erroDoDocumento('cpf', '11111111111')).toBe('Confira o CPF: um dos números não bate.');
  expect(erroDoDocumento('cpf', '11222333000181')).toBe('Aqui vai o CPF, com 11 números, e não o CNPJ.');
  expect(erroDoDocumento('cnpj', '112223330001')).toBe('Faltam 2 números no CNPJ.');
  expect(erroDoDocumento('documento', '11222333000182')).toBe('Confira o CNPJ: um dos números não bate.');
  expect(erroDoDocumento('documento', '5299')).toBe('Faltam números: o CPF tem 11 e o CNPJ tem 14.');
  for (const [f, v] of [['cpf', '52998224725'], ['cnpj', '11222333000181'], ['cnpj', '12ABC34501DE35'], ['documento', ''], ['cep', '1']] as const) expect(erroDoDocumento(f, v)).toBe('');
});

it('o que se lê sai no mesmo formato', () => {
  expect([documento('52998224725'), documento('11222333000181'), documento('outra coisa'), documento(null)]).toEqual(['529.982.247-25', '11.222.333/0001-81', 'outra coisa', '']);
  expect([telefone('61999990002'), telefone('5561999990002'), telefone('')]).toEqual(['(61) 99999-0002', '(61) 99999-0002', '']);
  expect([placa('ABC1234'), placa('ABC1D23')]).toEqual(['ABC-1234', 'ABC1D23']);
  expect([peso(32000), peso('8500.5'), percentual(1.25)]).toEqual(['32.000 kg', '8.500,5 kg', '1,25%']);
  expect([real(4500), real('124.30'), real(0)].map((v) => v.replace(/\s/g, ' '))).toEqual(['R$ 4.500,00', 'R$ 124,30', 'R$ 0,00']); // sempre com os dois centavos
  expect(chave('1'.repeat(44))).toBe(Array(11).fill('1111').join(' '));
});
