// A Nota enquanto ela não chega. A lista de onde a pessoa veio já disse a situação: o título e a forma saem de lá.
import { View } from 'react-native';

import { Bloco, Carregando, Osso, OssoDados, OssoLinhas, OssoSelo, OssoTitulo } from '../carregando';
import { Chamada, Coluna, Duas, Placa, Tela, useLargo, Voltar, type ResumoDaNota } from '../pecas';
import type { Nota } from './comum';
import { chamadaDa } from './situacao';

const vistas = new Map<string, ResumoDaNota>();
export const lembrarNotas = (notas: ResumoDaNota[] = []) => notas.forEach((n) => vistas.set(n.name, n));

/** O topo da tela de conferir, igual antes e depois de a Nota chegar. */
export const chamadaDoConferir = (situacao?: string): [string, string] => ['Confira a sua Nota', situacao === 'Rascunho' ? 'Rascunho guardado. Ainda não é documento.' : 'Compare com a DANFE e com o que você combinou.'];

export function NotaCarregando({ nome }: { nome: string }) {
  const largo = useLargo();
  const vista = vistas.get(nome);
  const situacao = vista && !vista.preparo && !vista.correcao ? vista.situacao : undefined;
  const conferir = situacao === 'Rascunho' || situacao === 'Pronta para emitir';
  const semMdfe = situacao === 'Só CT-e autorizado';
  const comQr = !situacao || situacao === 'Autorizada';
  const [titulo, sub] = conferir ? chamadaDoConferir(situacao) : situacao && ['Autorizada', 'Encerrada', 'Cancelada'].includes(situacao) ? chamadaDa(vista as unknown as Nota) : [];
  return (
    <Tela rodape={conferir && !largo ? <><Osso l="70%" /><Bloco /><Osso l="50%" /></> : undefined}>
      <Voltar href="/notas" texto="Notas" />
      {titulo && !conferir ? <Chamada titulo={titulo} sub={sub} /> : null}
      <Carregando oque="Abrindo a nota">
        {titulo && !conferir ? null : (
          <View style={{ gap: 10 }}>
            <OssoTitulo linhas={comQr ? 1 : situacao === 'Rejeitada' ? 3 : 2} ouvir={conferir || semMdfe || situacao === 'Rejeitada'} />
            {comQr ? null : <Osso l="86%" a={!largo && (semMdfe || situacao === 'Pronta para emitir') ? 52 : 26} />}
          </View>
        )}
        <Duas>
          <Coluna>
            <Placa>
              {comQr ? (
                <>
                  <OssoSelo />
                  <Bloco a={48} />
                  <View style={{ alignSelf: 'center' }}><Bloco l={256} a={256} /></View>
                  <Osso l="64%" />
                  <Osso l="52%" />
                </>
              ) : <><Osso l="62%" a={30} /><OssoLinhas n={3} /></>}
            </Placa>
          </Coluna>
          <Coluna estreita>
            <Placa><Osso l="56%" a={30} /><OssoDados n={5} /></Placa>
          </Coluna>
        </Duas>
      </Carregando>
    </Tela>
  );
}
