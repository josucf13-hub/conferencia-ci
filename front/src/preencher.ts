// O que é público o app preenche sozinho: o endereço pelo CEP e a empresa pelo CNPJ (rota/nucleo/consulta.py).
// Só entra no campo vazio: o que a pessoa já digitou fica, e o estado nunca vem sem a cidade dele. Sem resposta, nada muda e ela digita como antes.
import { chamar } from './api';

type Campos = Record<string, string | null | undefined>;

const buscar = (metodo: 'cep' | 'cnpj', valor: string): Promise<Campos> =>
  chamar(`rota.nucleo.consulta.${metodo}?${metodo}=${valor}`).catch(() => ({}));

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
