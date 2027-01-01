// A checagem dos testes (Jest e e2e): nenhum número que tenha formato no Brasil aparece cru na tela (src/formatos.ts).
export const CRU: [string, RegExp][] = [
  ['chave de 44 sem espaços', /(?<![\w.])[0-9A-Z]{6}[0-9]{38}(?!\w)/],
  ['CNPJ sem pontos', /(?<![\w./-])\d{14}(?!\w)/],
  // A razão social do MEI termina com o CPF ("ZE DA ESTRADA 11144477735"): é o nome registrado, fica como está.
  ['CPF ou celular sem pontos', /(?<![\w./-]|(?<!\w)(?!CPF )[A-Z]{2,} )\d{11}(?!\w)/],
  ['CEP sem traço', /CEP\D{0,12}\d{8}(?!\d)/],
  ['placa sem traço', /(?<![\w-])[A-Z]{3}\d{4}(?!\w)/],
  ['data do banco', /(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)/],
  ['dinheiro sem ponto ou vírgula', /R\$\s?(\d{4,}|\d+\.\d{1,2}(?!\d))/],
  ['peso ou distância sem ponto', /(?<![\d.,])(\d{4,}(,\d+)?|\d+\.\d{1,2})\s?(kg|km|quilos)(?!\w)/],
  ['percentual com ponto', /(?<!\d)\d+\.\d+\s?%/],
];

/** O que está cru em cada texto: "CNPJ sem pontos: 11222333000181". */
export const crus = (textos: string[]) =>
  textos.flatMap((t) => CRU.flatMap(([nome, regra]) => (regra.test(t) ? [`${nome}: ${t.slice(0, 160)}`] : [])));
