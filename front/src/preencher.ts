// O que é público o app preenche sozinho: o endereço pelo CEP e a empresa pelo CNPJ (rota/nucleo/consulta.py).
// Só entra no campo vazio: o que a pessoa já digitou fica, e o estado nunca vem sem a cidade dele. Sem resposta, nada muda e ela digita como antes.
import { chamar } from './api';

type Campos = Record<string, string | null | undefined>;
export const soDocumento = (v?: string | null) => (v ?? '').toUpperCase().replace(/[^0-9A-Z]/g, ''); // o CNPJ pode ter letras

/** Se os dois dígitos do fim conferem: um CPF ou CNPJ inteiro, e não um pela metade nem lido errado na folha. */
export function documentoCerto(doc: string) {
  const voltas = doc.length === 11 ? 10 : 8; // os pesos vão de 2 a 11 no CPF e de 2 a 9 no CNPJ, da direita para a esquerda
  const digito = (base: string) => {
    const resto = [...base].reverse().reduce((soma, c, i) => soma + (c.charCodeAt(0) - 48) * (2 + (i % voltas)), 0) % 11;
    return resto < 2 ? '0' : String(11 - resto);
  };
  return (doc.length === 11 || doc.length === 14) && digito(doc.slice(0, -2)) === doc.at(-2) && digito(doc.slice(0, -1)) === doc.at(-1);
}

const buscar = (metodo: 'cep' | 'cnpj', valor: string): Promise<Campos> =>
  chamar(`rota.nucleo.consulta.${metodo}?${metodo}=${valor}`).then((achou) => achou ?? {}).catch(() => ({}));

/** O nome da empresa do CNPJ (14 posições), ou nada: a seguradora se preenche pelo CNPJ dela. */
export const nomeDoCnpj = (cnpj: string) => completar('documento', cnpj, ['nome']).then((achou) => (achou?.campos({}) as { nome?: string } | undefined)?.nome);

// Depois de a pessoa mudar `campo` para `valor`: o que achar pelo CEP (8 números) ou pelo CNPJ (14) entra nas
// `chaves` que ainda estiverem vazias quando a resposta chegar: `campos` recebe o estado daquela hora, porque a pessoa
// segue digitando. `aviso`: a Receita não tem o CNPJ como ativo.
export async function completar(campo: string, valor: string, chaves: readonly string[], campoDoCnpj = 'documento') {
  const numeros = valor.toUpperCase().replace(/[^0-9A-Z]/g, '');
  const achou = campo === 'cep' && numeros.length === 8 ? await buscar('cep', numeros)
    : campo === campoDoCnpj && numeros.length === 14 ? await buscar('cnpj', numeros) : null;
  if (!achou || !Object.keys(achou).length) return null;
  const campos = <T extends Campos>(atual: T): T => ({ ...atual, ...Object.fromEntries(chaves.filter((c) => achou[c] && !atual[c] && (c !== 'uf' || !atual.municipio)).map((c) => [c, achou[c]])) });
  return { campos, aviso: achou.aviso ?? undefined };
}

const palavras = (v?: string | null) =>
  (v ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase().split(/[^0-9A-Z]+/).filter((p) => p.length > 1 && !/^(LTDA|ME|EPP|EIRELI|SA|CIA|DE|DO|DA|DOS|DAS)$/.test(p));
const igual = (a?: string | null, b?: string | null) => palavras(a).join() === palavras(b).join();
// A folha abrevia e a foto troca uma letra: é a mesma empresa se metade das palavras do nome mais curto bate.
const mesmoNome = (a: string, b: string) => {
  const [curto, longo] = [palavras(a), palavras(b)].sort((x, y) => x.length - y.length);
  return !curto.length || curto.filter((p) => longo.includes(p)).length * 2 >= curto.length;
};

/** O que veio da DANFE contra o cadastro público: o CNPJ é mesmo daquela empresa, e o CEP é daquela cidade? Só avisa: a nota
 *  pode ter outro local de entrega, então o endereço da folha fica. CPF não sai daqui. */
export async function conferirParte(quem: string, p: Campos): Promise<string[]> {
  const cnpj = soDocumento(p.documento), cep = soDocumento(p.cep);
  const [empresa, lugar] = await Promise.all([cnpj.length === 14 ? buscar('cnpj', cnpj) : {}, cep.length === 8 ? buscar('cep', cep) : {}] as Promise<Campos>[]);
  const onde = (c: Campos) => `${c.municipio}${c.uf ? ` (${c.uf})` : ''}`;
  const outraCidade = (c: Campos) => Boolean(c.municipio && p.municipio && (!igual(c.municipio, p.municipio) || (c.uf && p.uf && c.uf !== p.uf)));
  return [
    empresa.aviso,
    empresa.nome && p.nome && !mesmoNome(empresa.nome, p.nome) && `Na Receita, o CNPJ é de ${empresa.nome}. Na DANFE está ${p.nome}.`,
    outraCidade(empresa) && `Na Receita, o endereço é em ${onde(empresa)}. Ficou o da DANFE, em ${onde(p)}, que pode ser o local da entrega ou da coleta.`,
    empresa.municipio && !p.municipio && !lugar.municipio && 'A DANFE não deu para ler a cidade: ela veio do cadastro da Receita.',
    outraCidade(lugar) && `O CEP é de ${onde(lugar)}. Na DANFE está ${onde(p)}.`,
  ].filter(Boolean).map((texto) => `${quem}: ${texto}`);
}
