// Os campos do formulário da Nota (#55) e os códigos que eles usam. Só dados: as partes da tela leem daqui.
import { emNumero } from '../dinheiro';
import type { Formato } from '../formatos';
import { data, real } from '../pecas';
import type { Linha, Parcela, Parte } from './comum';

// Códigos dos XSD do CT-e 4.00 e do MDF-e 3.00.
export const TOMADOR = { '0': 'Remetente', '3': 'Destinatário' };
export const TIPO_CARGA = { '01': 'Granel sólido', '02': 'Granel líquido', '03': 'Frigorificada', '05': 'Carga geral', '06': 'Neogranel' };
export const SEGURO = { '1': 'Eu (emitente)', '2': 'Quem contratou o frete' };
// Quem deve contratar o seguro da carga (Lei 11.442/2007, art. 13, caput, § 4º, I, e § 7º) (#85).
export const AVISO_SEGURO: Record<string, string> = {
  '1': 'Quem transporta é quem contrata o seguro da carga (Lei 11.442/2007, art. 13). Use a sua apólice; a guardada em Seguro da carga entra sozinha.',
  '2': 'Na subcontratação do TAC, o seguro da carga é de quem contratou e emite o CT-e e o MDF-e (Lei 11.442/2007, art. 13, § 4º, I). Use a apólice e a averbação dele.',
};
export const SIM_NAO = { '0': 'Não', '1': 'Sim' };
export const PAGAMENTO = { '0': 'À vista', '1': 'A prazo' }; // indPag do MDF-e e IndPagamento do CIOT
// categCombVeic do MDF-e 3.00: o número de eixos do conjunto.
export const CATEGORIA = {
  '02': '2 eixos', '04': '3 eixos', '06': '4 eixos', '07': '5 eixos', '08': '6 eixos', '10': '7 eixos', '11': '8 eixos',
  '12': '9 eixos', '13': '10 eixos', '14': 'Mais de 10 eixos',
};

export const PERCURSO: Linha[] = [
  ['origem_municipio', 'Cidade de origem'], ['destino_municipio', 'Cidade de destino'],
];
// Primeiro o que preenche o resto: o CNPJ traz nome e endereço, e o CEP, rua, bairro e cidade. O estado vem com a cidade.
export const PARTE: Linha[] = [
  ['documento', 'CPF ou CNPJ'], ['nome', 'Nome'], ['ie', 'Inscrição estadual'], ['cep', 'CEP'], ['logradouro', 'Rua'], ['numero', 'Número'],
  ['bairro', 'Bairro'], ['municipio', 'Cidade'],
];
export const DA_PARTE = [...PARTE.map(([c]) => c), 'uf'];
/** O erro e a pendência do estado aparecem na cidade, que é onde ele se escolhe. */
export const naCidade = (campo: string) => campo.replace(/(^|[._])uf$/, '$1municipio');
export const CARGA: Linha[] = [
  ['produto', 'Produto'], ['ncm', 'NCM'], ['valor_carga', 'Valor da carga (R$)', true], ['peso', 'Peso (kg)', true],
  ['valor_frete', 'Valor do frete que você recebe (R$)', true], ['cep_carga', 'CEP onde carrega'], ['cep_descarga', 'CEP onde descarrega'],
];
export const CIOT: Linha[] = [
  ['ciot', 'CIOT'], ['ciot_documento', 'CPF ou CNPJ de quem gerou o CIOT'], ['pagamento_nome', 'Quem paga o frete'],
  ['pagamento_documento', 'CPF ou CNPJ de quem paga'], ['pagamento_pix', 'Sua chave PIX, onde você recebe o frete'],
  ['distancia_km', 'Distância da viagem (km)', true],
];
// A conta de quem recebe quando o combinado é transferência (infBanc do MDF-e, #101).
export const BANCO: Linha[] = [['pagamento_banco', 'Banco onde você recebe (3 números)'], ['pagamento_agencia', 'Agência onde você recebe']];
export const APOLICE: Linha[] = [
  ['seguro_documento', 'CPF ou CNPJ do responsável pelo seguro'], ['seguradora_cnpj', 'CNPJ da seguradora'],
  ['seguradora', 'Seguradora'], ['apolice', 'Número da apólice'], ['averbacao', 'Número da averbação'],
];
export const VALE_PEDAGIO: Linha[] = [
  ['vale_pedagio_fornecedor', 'CNPJ da fornecedora do vale-pedágio'], ['vale_pedagio_comprovante', 'Número do comprovante (IDVPO)'],
  ['vale_pedagio_valor', 'Valor do vale-pedágio (R$)', true], ['vale_pedagio_pagador', 'CPF ou CNPJ de quem pagou'],
];
// Na Nota preparada, o CIOT é do caminhão: outro caminhão exige outro CIOT (Portaria SUROC 6/2026, art. 6º, § 2º; #88).
export const PLACA_CIOT: Linha[] = [['ciot_placa', 'Placa do caminhão do CIOT']];
// O CIOT gerado pelo app pede o início e o término previstos: a ANTT encerra sozinha 5 dias depois do término (#89).
export const DATAS: Linha[] = [['viagem_inicio', 'Início previsto da viagem'], ['viagem_fim', 'Término previsto da viagem']];
export const PRAZO: Linha[] = [['pagamento_adiantamento', 'Adiantamento (R$)', true]]; // vAdiant do MDF-e (#55)
// O formato de cada campo pelo nome dele; sem formato, só o teclado de números quando o campo não tem letra.
export const formatoDe = (campo: string): Formato | undefined =>
  campo === 'peso' || campo === 'distancia_km' ? 'numero' : /valor|adiantamento/.test(campo) ? 'dinheiro' : /documento$|_pagador$/.test(campo) ? 'documento'
    : /cnpj|fornecedor$/.test(campo) ? 'cnpj' : /^cep/.test(campo) ? 'cep' : /placa$/.test(campo) ? 'placa' : /celular$/.test(campo) ? 'celular' : undefined;
export const comoDigita = (campo: string) => ({ formato: formatoDe(campo), ...(/^(ncm|ciot|numero)$/.test(campo) ? { keyboardType: 'number-pad' as const } : null) });
export const NUMEROS = new Set([...CARGA, ...CIOT, ...PRAZO, ...VALE_PEDAGIO].filter((l) => l[2]).map((l) => l[0]));
export const FORMULARIO = [...PERCURSO, ...CARGA, ...CIOT, ...BANCO, ...PRAZO, ...PLACA_CIOT, ...DATAS, ...APOLICE, ...VALE_PEDAGIO]
  .map((l) => l[0])
  .concat(['origem_uf', 'destino_uf', 'percurso', 'subcontratacao', 'trecho', 'ciot_digitado', 'pagamento_a_prazo', 'cte_transportadora', 'mdfe_transportadora', 'toma', 'tipo_carga', 'seguro_responsavel', 'declaracao', 'vale_pedagio_categoria'])
  .concat(['tac_documento', 'tac_email', 'tac_celular']); // Nota preparada pela Empresa (#88)
export const TAC: Linha[] = [['tac_documento', 'CPF ou CNPJ do TAC'], ['tac_email', 'E-mail do TAC'], ['tac_celular', 'Celular do TAC (WhatsApp)']];

// Uma parcela por linha, "2027-01-04 4200,00": o valor como nos outros campos.
export const lerParcelas = (texto: string): Parcela[] =>
  texto.split('\n').map((l) => l.trim().split(/\s+/)).filter((l) => l[0]).map(([vencimento, ...valor]) => ({ vencimento, valor: emNumero(valor.join('')) }));

export function aPrazo(adiantamento = '0', parcelas: Parcela[]) {
  const n = parcelas.length;
  return `A prazo: ${real(emNumero(adiantamento))} de adiantamento e ${n} ${n === 1 ? 'parcela' : 'parcelas'}${n ? `, a última em ${data(parcelas[n - 1].vencimento)}` : ''}`;
}

export function limpar(p: Parte): Parte {
  return Object.fromEntries(DA_PARTE.map((campo) => [campo, p[campo] ?? '']));
}
