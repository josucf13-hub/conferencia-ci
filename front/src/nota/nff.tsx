// O que sai na Nota Fiscal Fácil, o aplicativo do governo: a Nota inteira de quem só tem CPF ou só o MDF-e que a SVRS
// recusou pela série (#65). A tela mostra os dados na ordem em que o aplicativo pergunta, e as chaves voltam para esta Nota.
import { useState } from 'react';
import { Linking, Text } from 'react-native';

import { chamar } from '../api';
import { Botao, Campo } from '../componentes';
import { Aviso, LinhaLink, Lista } from '../pecas';
import { LerCodigo, NFF, Placa, useEstilos, type Agir, type Nota } from './comum';
import * as br from '../formatos';

const FEITA = 'Feita na Nota Fiscal Fácil';

/** Cada dado numa linha, [rótulo, o que se lê, o que se copia]: o toque copia o cru, porque a NFF pode não aceitar pontos nem R$. Sem a área de transferência (página fora de https), o texto se seleciona. */
function Dados({ dados }: { dados: NonNullable<Nota['nff']>['dados'] }) {
  const { e } = useEstilos();
  const [copiado, setCopiado] = useState('');
  const area = globalThis.navigator?.clipboard;
  if (!area) return dados.map(([rotulo, valor]) => <Text key={rotulo + valor} selectable style={e.texto}>{`${rotulo}: ${valor}`}</Text>);
  return (
    <Lista>
      {dados.map(([rotulo, valor, cru]) => {
        const este = rotulo + valor;
        const copiar = () => area.writeText(cru ?? valor).then(() => setCopiado(este), () => undefined);
        return <LinhaLink key={este} icone={copiado === este ? 'check' : 'copy'} tom={copiado === este ? 'ok' : undefined} titulo={valor} sub={copiado === este ? `${rotulo}: copiado` : rotulo} acao={copiar} />;
      })}
    </Lista>
  );
}

export function MdfeNaNff({ nota, agir }: { nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  const [camera, setCamera] = useState(false);
  const [refazendo, setRefazendo] = useState(false);
  const [chave, setChave] = useState('');
  const [cte, setCte] = useState('');
  const feita = nota?.situacao === FEITA;
  const mdfes = nota?.nff?.mdfes ?? 1; // a SVRS recusou a série em cada um: um MDF-e por estado
  const varias = (nota?.entregas?.length ?? 0) > 1; // uma emissão na NFF por entrega: várias chaves
  if (!nota?.nff || !(nota.nff.inteira || nota.situacao === 'Só CT-e autorizado')) return null;
  const { inteira, passos, dados, links = [] } = nota.nff;
  const guardar = (chaveDoMdfe: string) => agir(() => chamar(`${NFF}.guardar_mdfe`, { nota: nota.name, chave: chaveDoMdfe }));
  const guardarTudo = () => agir(() => chamar(`${NFF}.guardar_chaves`, { nota: nota.name, cte, mdfe: chave }));
  return (
    <Placa titulo={inteira ? (feita ? 'Na Nota Fiscal Fácil' : 'Emita na Nota Fiscal Fácil') : 'MDF-e na Nota Fiscal Fácil'}>
      {inteira && !feita ? <Aviso tom="aviso" titulo="Esta Nota ainda não vale" texto="Só saia com a carga depois que a Nota Fiscal Fácil autorizar o CT-e e o MDF-e." /> : null}
      {feita ? null : passos.map((p, i) => <Text key={p} style={e.texto}>{`${i + 1}. ${p}`}</Text>)}
      {feita ? null : links.map(([texto, url]) => <LinhaLink key={url} icone="smartphone" titulo={texto} acao={() => Linking.openURL(url)} />)}
      {feita ? null : <Dados dados={dados} />}
      {nota.mdfe_nff_chave ? (
        <>
          {feita ? <Text selectable style={e.texto}>{`CT-e: ${String(nota.cte_nff_chaves).split('\n').map(br.chave).join(', ')}.`}</Text> : null}
          <Text selectable style={e.texto}>{`MDF-e da NFF guardado nesta nota: ${String(nota.mdfe_nff_chave).split('\n').map(br.chave).join(', ')}.`}</Text>
          <Text style={e.texto}>{varias ? 'Depois da última entrega, com todos os MDF-e encerrados na NFF, toque aqui.' : 'Ao descarregar, encerre o MDF-e na NFF e toque aqui.'}</Text>
          <Botao e={e} texto="Já encerrei na NFF" acao={() => agir(() => chamar(`${NFF}.encerrei`, { nota: nota.name }))} />
          {refazendo ? (
            <>
              <Text style={e.texto}>{feita ? 'As chaves saem desta Nota, e ela volta a abrir para você mudar ou guardar as chaves certas. Nada muda na Nota Fiscal Fácil.' : 'A chave sai desta Nota, para você guardar a certa. Nada muda na Nota Fiscal Fácil.'}</Text>
              <Botao e={e} texto={feita || mdfes > 1 ? 'Tirar as chaves desta Nota' : 'Tirar a chave desta Nota'} acao={() => agir(() => chamar(`${NFF}.refazer`, { nota: nota.name })).then(() => setRefazendo(false))} secundario />
            </>
          ) : <Botao e={e} texto="Chave errada ou cancelei na NFF" acao={() => setRefazendo(true)} secundario />}
        </>
      ) : inteira ? (
        <>
          <Campo e={e} rotulo={varias ? 'As chaves dos CT-e, uma por linha' : 'Os 44 números da chave do CT-e'} formato={varias ? 'chaves' : 'chave'} valor={cte} mudar={setCte} linhas={varias} />
          <Campo e={e} rotulo={varias ? 'As chaves dos MDF-e, uma por linha' : 'Os 44 números da chave do MDF-e'} formato={varias ? 'chaves' : 'chave'} valor={chave} mudar={setChave} linhas={varias} />
          <Botao e={e} texto="Guardar as chaves" acao={guardarTudo} />
        </>
      ) : (
        <>
          <LerCodigo texto="Ler o código de barras do DAMDFE" aberto={camera} alternar={() => setCamera(!camera)} modelo="58" aoLer={(c) => (mdfes > 1 ? setChave((atual) => (atual.replace(/ /g, '').includes(c.chave) ? atual : [atual.trim(), br.chave(c.chave)].filter(Boolean).join('\n'))) : guardar(c.chave))} />
          <Campo e={e} rotulo={mdfes > 1 ? `As ${mdfes} chaves dos MDF-e feitos na NFF, uma por linha` : 'Os 44 números da chave do MDF-e feito na NFF'} formato={mdfes > 1 ? 'chaves' : 'chave'} valor={chave} mudar={setChave} linhas={mdfes > 1} />
          <Botao e={e} texto={mdfes > 1 ? 'Guardar as chaves dos MDF-e' : 'Guardar a chave do MDF-e'} acao={() => guardar(chave)} secundario />
        </>
      )}
    </Placa>
  );
}
