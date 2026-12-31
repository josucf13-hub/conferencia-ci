// O Ouvir lê por extenso (design/escrita/voz.md, regra 8): a tela mostra "R$ 6.000,00" e "42 km", e a voz diz "6 mil reais"
// e "42 quilômetros". Só mexe no que a voz do aparelho lê mal; o resto passa igual.
const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
const ESTADOS: Record<string, string> = {
  AC: 'Acre', AL: 'Alagoas', AP: 'Amapá', AM: 'Amazonas', BA: 'Bahia', CE: 'Ceará', DF: 'Distrito Federal', ES: 'Espírito Santo', GO: 'Goiás', MA: 'Maranhão', MT: 'Mato Grosso',
  MS: 'Mato Grosso do Sul', MG: 'Minas Gerais', PA: 'Pará', PB: 'Paraíba', PR: 'Paraná', PE: 'Pernambuco', PI: 'Piauí', RJ: 'Rio de Janeiro', RN: 'Rio Grande do Norte',
  RS: 'Rio Grande do Sul', RO: 'Rondônia', RR: 'Roraima', SC: 'Santa Catarina', SP: 'São Paulo', SE: 'Sergipe', TO: 'Tocantins',
};

const emReais = (inteiro: string, centavos = '00') => {
  const n = Number(inteiro.replaceAll('.', ''));
  const reais = n >= 1000 && n < 1_000_000 && n % 1000 === 0 ? `${n / 1000} mil reais` : `${inteiro} ${n === 1 ? 'real' : 'reais'}`;
  return Number(centavos) ? `${reais} e ${Number(centavos)} centavos` : reais;
};
const emHoras = (h: string, m: string) => `${Number(h)} ${Number(h) === 1 ? 'hora' : 'horas'}${Number(m) ? ` e ${Number(m)}` : ''}`;

export const porExtenso = (texto: string) =>
  texto
    .replace(/R\$\s?(\d[\d.]*\d|\d)(?:,(\d{2}))?/g, (_, inteiro, centavos) => emReais(inteiro, centavos))
    .replace(/(\d{2})\/(\d{2})\/\d{4}(?: (?=\d{2}:\d{2}))?/g, (achado, d, m) => (MESES[m - 1] ? `${Number(d)} de ${MESES[m - 1]}${achado.endsWith(' ') ? ', às ' : ''}` : achado))
    .replace(/\b(\d{2}):(\d{2})\b/g, (_, h, m) => emHoras(h, m))
    .replace(/\b([\d.,]*\d) (km|t)\b/g, (_, n, unidade) => `${n} ${unidade === 'km' ? 'quilômetro' : 'tonelada'}${n === '1' ? '' : 's'}`)
    .replace(/(\p{L})\/([A-Z]{2})\b/gu, (achado, antes, uf) => (ESTADOS[uf] ? `${antes}, ${ESTADOS[uf]}` : achado));
