// O Início do computador (design/DESIGN.md, "Painel do computador"): soltar o PDF da DANFE ou colar a chave, o que
// precisa da pessoa e as últimas Notas. O que falta para emitir fica marcado no menu do lado.
import { router } from 'expo-router';
import { useEffect } from 'react';
import { Text, View } from 'react-native';

import { Carregando, OssoLinhas, OssoTabela } from './carregando';
import { levarDanfe } from './danfe';
import type { Nota } from './nota/comum';
import { BotaoLink, Coluna, Duas, e, LinhaLink, LinkTexto, Lista, Placa, TabelaDeNotas, Texto, rotaDa, type ResumoDaNota } from './pecas';
import { SoltarDanfe } from './soltar-danfe';
import { anima } from './tema';

const daNota = (nome: string) => ({ pathname: '/nota' as const, params: { nome } });
/** O que não pode passar nas últimas Notas, igual no celular e no computador. Sem o MDF-e, a carga não pode rodar e o CIOT segue aberto. */
export function avisosDasNotas(notas?: ResumoDaNota[]) {
  const semMdfe = notas?.find((n) => n.situacao === 'Só CT-e autorizado' && !n.mdfe_dela);
  const semODela = notas?.find((n) => n.mdfe_dela === 'falta');
  const recusada = notas?.find((n) => n.situacao === 'Rejeitada');
  return [
    semMdfe && <LinhaLink key="semMdfe" icone="octagon-alert" tom="erro" titulo="Uma Nota está sem o MDF-e" sub={`${rotaDa(semMdfe)}. Não saia com a carga`} href={daNota(semMdfe.name)} />,
    semODela && <LinhaLink key="semODela" icone="files" tom="aviso" titulo="Guarde o MDF-e da transportadora" sub={rotaDa(semODela)} href={daNota(semODela.name)} />,
    recusada && <LinhaLink key="recusada" icone="octagon-alert" tom="erro" titulo={recusada.falta_cte ? 'Falta o CT-e de uma entrega' : 'A SEFAZ recusou uma Nota'} sub={`${rotaDa(recusada)}. Veja o que corrigir`} href={daNota(recusada.name)} />,
  ].filter(Boolean);
}

/** preparar: a Empresa sem caminhão não emite; ela prepara a Nota para o caminhoneiro contratado. */
let quantasPediam = 1; // da última vez: trocando de tela, a espera já tem a altura certa
export function InicioDoPainel({ notas, aberta, pronta, preparar, erro, buscando }: { preparar?: boolean; buscando?: boolean; erro?: string; notas?: ResumoDaNota[]; aberta?: Nota; pronta?: ResumoDaNota }) {
  const rascunho = notas?.find((n) => n.situacao === 'Rascunho' && !n.preparo);
  const precisa = [
    aberta && <LinhaLink key="aberta" icone="route" tom="info" titulo={`Já descarregou${aberta.destino_municipio ? ` em ${aberta.destino_municipio}` : ''}?`} sub="O MDF-e está aberto" href={daNota(aberta.name)} />,
    ...avisosDasNotas(notas),
    pronta && <LinhaLink key="pronta" icone="file-check" tom="ok" titulo="Uma Nota está pronta para conferir" sub={`${rotaDa(pronta)}. Ainda não é documento`} href={daNota(pronta.name)} />,
    rascunho && <LinhaLink key="rascunho" icone="pencil" tom="aviso" titulo="Uma Nota ficou no rascunho" sub={rotaDa(rascunho)} href={daNota(rascunho.name)} />,
  ].filter(Boolean);
  useEffect(() => void (buscando || (quantasPediam = Math.max(1, precisa.length))));
  return (
    <>
      <Text role="heading" aria-level={1} style={[e.titulo, e.tituloLargo]}>Início</Text>
      <Duas>
        <Coluna>
          {preparar ? (
            <Placa titulo="Prepare a Nota para quem vai levar">
              <Texto>Você preenche o frete, o CIOT e o seguro. O caminhoneiro contratado recebe um link, confere e emite.</Texto>
              <BotaoLink secundario href={{ pathname: '/nota', params: { preparar: '1' } }} texto="Preparar Nota" />
            </Placa>
          ) : (
            <SoltarDanfe aoLevar={(ler) => (levarDanfe(ler), router.push('/nota'))} />
          )}
        </Coluna>
        <Coluna estreita>
          <Text role="heading" aria-level={2} style={e.tituloPlaca}>Precisa de você</Text>
          {buscando ? (
            <Carregando oque="Buscando o que precisa de você"><OssoLinhas n={quantasPediam} icone /></Carregando>
          ) : precisa.length ? <View style={anima.surge}><Lista>{precisa}</Lista></View> : <Texto apoio>{erro || !notas ? 'Não deu para buscar as suas Notas.' : 'Nada esperando por você nas últimas Notas.'}</Texto>}
        </Coluna>
      </Duas>
      <View style={{ gap: 14 }}>
        <View style={e.entre}>
          <Text role="heading" aria-level={2} style={e.tituloPlaca}>Últimas Notas</Text>
          {buscando || notas?.length ? <LinkTexto href="/notas" texto="Ver todas" /> : null}
        </View>
        {buscando ? (
          <Carregando oque="Buscando as suas Notas" vao={0}><TabelaDeNotas notas={[]} /><OssoTabela n={5} /></Carregando>
        ) : notas?.length ? <View style={anima.surge}><TabelaDeNotas notas={notas.slice(0, 5)} /></View> : notas ? <Texto apoio>Nenhuma nota ainda.</Texto> : null}
      </View>
    </>
  );
}
