// O estado por extenso, com a preposição que ele pede: "em Goiás", "na Bahia", "no Paraná". O servidor devolve a sigla.
const ONDE: Record<string, string> = {
  AC: 'no Acre', AL: 'em Alagoas', AM: 'no Amazonas', AP: 'no Amapá', BA: 'na Bahia', CE: 'no Ceará', DF: 'no Distrito Federal',
  ES: 'no Espírito Santo', GO: 'em Goiás', MA: 'no Maranhão', MG: 'em Minas Gerais', MS: 'em Mato Grosso do Sul', MT: 'em Mato Grosso',
  PA: 'no Pará', PB: 'na Paraíba', PE: 'em Pernambuco', PI: 'no Piauí', PR: 'no Paraná', RJ: 'no Rio de Janeiro', RN: 'no Rio Grande do Norte',
  RO: 'em Rondônia', RR: 'em Roraima', RS: 'no Rio Grande do Sul', SC: 'em Santa Catarina', SE: 'em Sergipe', SP: 'em São Paulo', TO: 'no Tocantins',
};
export const noEstado = (uf: string) => ONDE[uf] ?? `em ${uf}`;
export const estado = (uf: string) => ONDE[uf]?.replace(/^\S+ /, '') ?? uf;
/** As 27 siglas, na ordem dos nomes. */
export const UFS = Object.keys(ONDE).sort((a, b) => estado(a).localeCompare(estado(b), 'pt-BR'));
