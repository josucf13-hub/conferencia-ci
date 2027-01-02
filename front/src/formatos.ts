// Números e datas no formato do Brasil, num lugar só: a máscara de cada campo e o que a pessoa lê (rota/nucleo/formatos.py é o par
// no servidor). O estado e o servidor continuam com o valor cru: só os números do documento, "4500,50" no dinheiro.
import { dinheiro } from './dinheiro';

export type Formato = 'cpf' | 'cnpj' | 'documento' | 'celular' | 'cep' | 'placa' | 'chave' | 'chaves' | 'data' | 'data_hora' | 'dinheiro' | 'numero' | 'percentual';
const CASAS: Partial<Record<Formato, number>> = { dinheiro: 2, numero: 3, percentual: 4 }; // casas depois da vírgula

const digitos = (t: string) => t.replace(/\D/g, '');
const letrasENumeros = (t: string) => t.toUpperCase().replace(/[^0-9A-Z]/g, '');
/** Põe os números nos lugares do molde, até onde houver: "000.000.000-00". */
const encaixar = (cru: string, molde: string) => {
  let i = 0;
  let saida = '';
  for (const c of molde) {
    if (i >= cru.length) break;
    saida += c === '0' ? cru[i++] : c;
  }
  return saida;
};
const CPF = '000.000.000-00';
const CNPJ = '00.000.000/0000-00';
const eCnpj = (cru: string) => cru.length > 11 || /[A-Z]/.test(cru); // o CNPJ pode ter letras (NT Conjunta 2025.001)
const semPais = (cru: string) => (cru.length > 11 && cru.startsWith('55') ? cru.slice(2) : cru);
const milhar = (inteiro: string) => inteiro.replace(/\B(?=(\d{3})+$)/g, '.');

/** O número do estado em [inteiro, centavos ou undefined]. O número do servidor não passa pela regra do ponto de milhar. */
function partes(valor: string | number): [string, string | undefined] {
  const [inteiro, resto] = (typeof valor === 'number' ? String(valor) : dinheiro(valor)).replace(/[^\d.]/g, '').split('.');
  return [inteiro.replace(/^0+(?=\d)/, ''), resto];
}

const MASCARA: Record<Exclude<Formato, 'dinheiro' | 'numero' | 'percentual'>, (cru: string) => string> = {
  cpf: (c) => encaixar(c, eCnpj(c) ? CNPJ : CPF),
  cnpj: (c) => encaixar(c, CNPJ),
  documento: (c) => encaixar(c, eCnpj(c) ? CNPJ : CPF),
  celular: (c) => encaixar(c, c.length > 10 ? '(00) 00000-0000' : '(00) 0000-0000'),
  cep: (c) => encaixar(c, '00000-000'),
  placa: (c) => (/^[A-Z]{3}\d{2}/.test(c) ? `${c.slice(0, 3)}-${c.slice(3)}` : c), // a Mercosul tem letra no quinto lugar e vai sem traço
  chave: (c) => c.replace(/(.{4})(?=.)/g, '$1 '),
  chaves: (c) => c.split('\n').map((l) => MASCARA.chave(l)).join('\n'),
  data: (c) => encaixar(c, '00/00/0000'),
  data_hora: (c) => encaixar(digitos(c), '00/00/0000 00:00'),
};

const LIMPEZA: Record<keyof typeof MASCARA, (texto: string) => string> = {
  // Quem cola um CNPJ no campo do CPF precisa ver que errou, e não um CPF cortado.
  cpf: (t) => (digitos(t).length === 14 ? digitos(t) : digitos(t).slice(0, 11)),
  cnpj: (t) => letrasENumeros(t).slice(0, 14),
  documento: (t) => letrasENumeros(t).slice(0, 14),
  celular: (t) => semPais(digitos(t)).slice(0, 11),
  cep: (t) => digitos(t).slice(0, 8),
  placa: (t) => letrasENumeros(t).slice(0, 7),
  chave: (t) => letrasENumeros(t).slice(0, 44),
  // Linha com mais de 44 números são chaves coladas juntas.
  chaves: (t) => t.split('\n').map((l) => letrasENumeros(l).replace(/(.{44})(?=.)/g, '$1\n')).join('\n'),
  data: (t) => digitos(t).slice(0, 8),
  data_hora: (t) => MASCARA.data_hora(t),
};

/** O que aparece no campo. Enquanto ninguém o muda (`editando` falso), o dinheiro mostra os dois centavos. */
export function mostrar(formato: Formato, valor?: string | number | null, editando = true): string {
  if (valor === null || valor === undefined || valor === '') return '';
  const casas = CASAS[formato];
  if (!casas) return MASCARA[formato as keyof typeof MASCARA](LIMPEZA[formato as keyof typeof MASCARA](String(valor)));
  const [inteiro, resto] = partes(valor);
  if (!inteiro && resto === undefined) return '';
  const centavos = formato === 'dinheiro' && !editando ? (resto ?? '').padEnd(2, '0') : editando ? resto : resto || undefined;
  return milhar(inteiro || '0') + (centavos === undefined ? '' : `,${centavos}`);
}

/** O número digitado: os pontos da tela são os que a máscara pôs. O ponto que a pessoa digita fica no cru até se saber: com três
 * números depois é milhar ("8.500"), com dois são os centavos de um teclado sem vírgula. */
function limparNumero(texto: string, antes: string, posto: string, cru: string, casas: number, cursor: number) {
  if (posto.length > 1 && (!antes || /[.,]/.test(posto))) { // colado
    const [inteiro, resto] = partes(texto);
    return inteiro + (resto === undefined ? '' : `,${resto.slice(0, casas)}`);
  }
  const tinha = cru.match(/[.,]/)?.[0];
  if (antes.includes(',') && !texto.includes(',')) { // a vírgula saiu: os centavos que sobraram depois do cursor saem junto
    const inteiro = digitos(texto) === digitos(antes) ? antes.split(',')[0] : texto.slice(0, cursor);
    return digitos(inteiro).replace(/^0+(?=\d)/, '');
  }
  const novo = tinha ? undefined : posto.match(/[.,]/)?.[0];
  const corte = novo ? comum(antes, texto) : texto.indexOf(',');
  const inteiro = digitos(corte < 0 ? texto : texto.slice(0, corte)).replace(/^0+(?=\d)/, '');
  if (corte < 0) return inteiro;
  const sinal = novo ?? tinha ?? ',';
  const resto = digitos(texto.slice(corte));
  if (sinal === '.' && resto.length === 3 && inteiro !== '0') return inteiro + resto;
  return `${inteiro || '0'}${sinal}${resto.slice(0, casas)}`;
}

/** Quantos caracteres do começo são iguais. */
function comum(a: string, b: string) {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return i;
}

const conta = (texto: string, sinais: RegExp) => [...texto].filter((c) => sinais.test(c)).length;

/** Do texto digitado, apagado ou colado para o valor cru, e onde o cursor fica no texto novo. `adiante`: a tecla Delete. */
export function limpar(formato: Formato, texto: string, valor?: string | number | null, { cursor = texto.length, adiante = false, editando = true } = {}) {
  const antes = mostrar(formato, valor, editando);
  const casas = CASAS[formato];
  const inicio = Math.min(comum(antes, texto), cursor);
  // Apagou só o ponto ou o traço da máscara: ela o poria de volta, e o cursor não andaria. Sai o número ao lado.
  const separador = antes.length === texto.length + 1 && antes.slice(0, cursor) + antes.slice(cursor + 1) === texto ? antes[cursor] : '';
  if (separador && !(casas ? /[\d,]/ : /[0-9A-Z\n]/i).test(separador)) {
    if (adiante) texto = texto.slice(0, cursor) + texto.slice(cursor + 1);
    else {
      texto = texto.slice(0, Math.max(cursor - 1, 0)) + texto.slice(cursor);
      cursor = Math.max(cursor - 1, 0);
    }
  }
  const posto = texto.slice(inicio, Math.max(cursor, inicio + texto.length - antes.length));
  const cru = casas ? limparNumero(texto, antes, posto, !editando ? antes.replace(/\./g, '') : typeof valor === 'number' ? String(valor) : valor ?? '', casas, cursor) : LIMPEZA[formato as keyof typeof MASCARA](texto);
  const novo = mostrar(formato, cru);
  if (cursor >= texto.length) return { cru, cursor: novo.length };
  const sinais = casas ? /[\d,]/ : /[0-9A-Z\n]/i;
  let faltam = conta(texto.slice(0, cursor), sinais);
  let i = 0;
  while (i < novo.length && faltam > 0) if (sinais.test(novo[i++])) faltam--;
  return { cru, cursor: i };
}

// Módulo 11 da Receita; no CNPJ com letras, cada caractere vale o código dele menos 48 (NT Conjunta 2025.001).
function digitosBatem(cru: string) {
  const cnpj = cru.length === 14;
  const base = cru.length - 2;
  if (/^(.)\1*$/.test(cru) || !/^\d\d$/.test(cru.slice(base))) return false;
  return [base, base + 1].every((n) => {
    const soma = [...cru.slice(0, n)].reduce((s, c, i) => s + (c.charCodeAt(0) - 48) * (cnpj ? ((n - 1 - i) % 8) + 2 : n + 1 - i), 0);
    const resto = soma % 11;
    return Number(cru[n]) === (resto < 2 ? 0 : 11 - resto);
  });
}

/** O que há de errado no CPF ou CNPJ, para mostrar junto do campo; vazio se está certo, em branco ou é outro formato. */
export function erroDoDocumento(formato: Formato | undefined, valor?: string | null): string {
  if (!valor || !formato || !['cpf', 'cnpj', 'documento'].includes(formato)) return '';
  const cru = letrasENumeros(valor);
  if (formato === 'cpf' && cru.length === 14) return 'Aqui vai o CPF, com 11 números, e não o CNPJ.';
  if (formato === 'documento' && cru.length < 11) return 'Faltam números: o CPF tem 11 e o CNPJ tem 14.';
  const nome = formato === 'cnpj' || eCnpj(cru) ? 'CNPJ' : 'CPF';
  const faltam = (nome === 'CNPJ' ? 14 : 11) - cru.length;
  if (faltam > 0) return faltam === 1 ? `Falta 1 número no ${nome}.` : `Faltam ${faltam} números no ${nome}.`;
  return digitosBatem(cru) ? '' : `Confira o ${nome}: um dos números não bate.`;
}

// O que a pessoa lê. O que não tem o tamanho esperado volta como veio: nunca some nem se corta um dado.
const inteiro = (formato: Formato, tamanhos: number[]) => (valor?: string | null) => {
  const cru = LIMPEZA[formato as keyof typeof MASCARA](valor ?? '');
  return tamanhos.includes(cru.length) ? mostrar(formato, cru) : (valor ?? '');
};
export const documento = inteiro('documento', [11, 14]);
export const telefone = inteiro('celular', [10, 11]);
export const cep = inteiro('cep', [8]);
export const placa = inteiro('placa', [7]);
export const chave = inteiro('chave', [44]);
export const numero = (valor: string | number, casas = 3) => Number(valor).toLocaleString('pt-BR', { maximumFractionDigits: casas });
export const peso = (kg: string | number) => `${numero(kg)} kg`;
export const percentual = (valor: string | number) => `${numero(valor, 4)}%`;
/** Sempre com os dois centavos (R$ 6.000,00), como no e-mail e no PDF; o protótipo os cortava. Aceita o "124.30" do servidor. */
export const real = (valor: string | number) => Number(valor).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
/** A chave PIX: CPF, CNPJ e celular com +55 ganham os pontos; e-mail e chave aleatória ficam como estão. */
export const pix = (valor: string) => (/^\+55\d{10,11}$/.test(valor) ? telefone(valor.slice(3)) : /^[0-9A-Z]{12}\d{2}$/.test(valor) || (/^\d{11}$/.test(valor) && digitosBatem(valor)) ? documento(valor) : /^\d{11}$/.test(valor) ? telefone(valor) : valor);
export const diaMes = (iso: string) => iso.slice(5, 10).split('-').reverse().join('/');
export const data = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');
/** "2026-12-25 14:03:11" do servidor: 25/12/2026, 14h03. */
export const dataHora = (iso: string) => `${data(iso)}, ${iso.slice(11, 13)}h${iso.slice(14, 16)}`;
const LIGACAO = ['da', 'das', 'de', 'do', 'dos', 'e'];
/** Nome de pessoa todo em maiúsculas, só para mostrar: JOAO DA SILVA vira Joao da Silva. O guardado, que vai na Nota, não muda. */
export const nomeDePessoa = (nome: string) =>
  nome !== nome.toUpperCase()
    ? nome
    : nome.toLowerCase().replace(/(^|[\s'’-])(\p{L}+)/gu, (_, antes: string, parte: string) => antes + (antes && LIGACAO.includes(parte) ? parte : parte[0].toUpperCase() + parte.slice(1)));
