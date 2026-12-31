// O que a leitura da foto deixou vazio por falta de segurança (#99): o app diz em palavras o que falta preencher e, com
// sinal, oferece mandar a foto ao servidor, que também lê o produto. A foto só sai do aparelho no toque da pessoa.
import { Botao } from '../componentes';
import { enviarFoto } from '../danfe';
import { Aviso, botoes, Texto } from '../pecas';
import { useSemSinal } from '../sinal';
import type { Agir } from './comum';
import type { Formulario } from './formulario';

const NOMES: Record<string, string> = {
  produto: 'o produto',
  peso: 'o peso da carga',
  chave: 'a chave da NF-e',
  'remetente.nome': 'o nome de quem manda',
  'remetente.documento': 'o CPF ou CNPJ de quem manda',
  'destinatario.nome': 'o nome de quem recebe',
  'destinatario.documento': 'o CPF ou CNPJ de quem recebe',
  'destinatario.uf': 'a UF de quem recebe',
  'transportador.nome': 'o nome da transportadora',
  'transportador.documento': 'o CPF ou CNPJ da transportadora',
};

export const faltaPreencher = (naoLidos: string[]) => {
  const nomes = naoLidos.map((c) => NOMES[c] ?? c);
  return nomes.length ? `Falta preencher: ${nomes.join(', ')}. A foto não deixou ler com segurança.` : '';
};

export function NaoLidos({ f, nota, agir }: { f: Formulario; nota?: string; agir: Agir }) {
  const semSinal = useSemSinal();
  const texto = faltaPreencher(f.naoLidos);
  if (!texto) return null;
  const foto = f.fotoLocal;
  return (
    <Aviso tom="aviso" titulo="Preencha o que faltou" texto={texto}>
      {foto && !semSinal ? (
        <>
          <Texto>O servidor pode ler a foto e preencher o que faltou, o produto também. A foto sai do celular, fica guardada até 24 horas só para a leitura e é apagada depois. Só vai se você tocar.</Texto>
          <Botao e={botoes} secundario texto="Enviar a foto para o servidor ler" acao={() => agir(async () => {
            f.preencher(await enviarFoto(foto, nota), true); // só vazios: o que você digitou não é trocado
          })} />
        </>
      ) : null}
    </Aviso>
  );
}
