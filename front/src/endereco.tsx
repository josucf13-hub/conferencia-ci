// O endereço do emitente, igual em Documentos e na Empresa: a cidade se escolhe na lista e o CEP preenche o resto.
import { CampoCidade } from './cidade';
import { Campo } from './componentes';
import { CampoPreenchido } from './confira';
import { completar } from './preencher';

// TEndereco do CT-e 4.00; o servidor confere CEP e código IBGE.
export const ENDERECO = [
  ['cep', 'CEP'], ['logradouro', 'Rua'], ['numero', 'Número'], ['complemento', 'Complemento'], ['bairro', 'Bairro'],
  ['municipio', 'Cidade'],
] as const;
export const ENDERECO_CHAVES = [...ENDERECO.map(([c]) => c), 'uf'] as const; // o estado vem com a cidade

type Valores = Record<string, string>;
/** `conferir`: o que já veio fica numa linha, e só o que faltou abre para digitar. */
type Props = { valor: Valores; mudar: (novo: (atual: Valores) => Valores) => void; conferir?: boolean };
type Chave = (typeof ENDERECO)[number][0];

export function CampoDoEndereco({ c, valor, mudar, conferir, autoFocus }: Props & { c: Chave; autoFocus?: boolean }) {
  const em = (c: string) => (v: string) => {
    mudar((atual) => ({ ...atual, [c]: v }));
    completar(c, v, ENDERECO_CHAVES).then((achou) => achou && mudar(achou.campos));
  };
  const rotulo = ENDERECO.find(([x]) => x === c)![1];
  if (c === 'municipio') return <CampoCidade rotulo={rotulo} valor={valor[c]} uf={valor.uf} mudar={(municipio, uf) => (em('municipio')(municipio), em('uf')(uf))} />;
  const Peca = conferir ? CampoPreenchido : Campo;
  return <Peca rotulo={rotulo} valor={valor[c]} mudar={em(c)} formato={c === 'cep' ? 'cep' : undefined} autoFocus={autoFocus} {...(c === 'numero' ? { keyboardType: 'number-pad' } : null)} />;
}

export const CamposDoEndereco = (props: Props) => ENDERECO.map(([c]) => <CampoDoEndereco key={c} c={c} {...props} />);
