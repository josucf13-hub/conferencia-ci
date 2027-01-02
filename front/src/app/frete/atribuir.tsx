// Atribuir Frete (#112, #127): os Fretes que esperam quem dirige e, num deles (`f`), a escolha do Motorista e do caminhão.
// API: rota.frete.contratacao.meus (a lista, com a situação de cada Viagem), viagem.abrir (o nome da Viagem do Frete) e,
// em Atribuir, rota.frete.atribuicao.
import { Link, useLocalSearchParams, type Href } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Atribuir } from '../../atribuir';
import { Carregando, OssoCampos, OssoDados, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao } from '../../componentes';
import { asPlacas, FECHADO, quando, real, type FreteFechado } from '../../frete';
import type { NomeIcone } from '../../icones';
import { Aviso, botoes, BotaoLink, Coluna, Colunas, Duas, e, LinhaLink, LinkTexto, Lista, Placa, Recolhido, SeloDoFrete, Tela, Texto, Titulo, Trajeto, useLargo, Valor, Vazio, Voltar, type Tom } from '../../pecas';
import { terminou } from '../../pendencias';
import { useAoVoltar } from '../../reler';
import type { Viagem } from '../../viagem';

type Lido = { f?: string; fretes: FreteFechado[]; viagem?: Viagem | null };
const LISTA = '/frete/atribuir';
const DO_REPASSE = 'Nenhum TAC fechou ainda. Abra o repasse para ver os candidatos, convidar um TAC ou mudar o valor. Para levar você mesmo, retire antes o repasse.';
const ANTES_DA_SAIDA = ['A atribuir', 'Aguardando Motorista', 'Atribuída'];

export default function AtribuirFrete() {
  const { f } = useLocalSearchParams<{ f?: string }>();
  const [ultimo, setLido] = useState<Lido>();
  const [erro, setErro] = useState('');
  const vez = useRef(0); // só vale a última leitura
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const [{ fretes }, aberta] = await Promise.all([chamar('rota.frete.contratacao.meus'), f ? chamar('rota.frete.viagem.abrir', { frete: f }) : undefined]);
      if (minha !== vez.current) return;
      setLido({ f, fretes, viagem: aberta?.viagem });
      setErro('');
    } catch (motivo) {
      if (minha !== vez.current) return;
      const { message } = motivo as Error;
      setErro(message);
      if (message === FECHADO) setLido(undefined);
    }
  }, [f]);
  useAoVoltar(ler);

  const lido = ultimo?.f === f ? ultimo : undefined; // de um Frete para outro, a Viagem do anterior não vale
  const meus = (lido?.fretes ?? []).filter((x) => x.lado === 'Contratado' && !terminou(x) && x.situacao !== 'Cancelamento pendente'); // o que está caindo se resolve em Cancelar
  const com = (viagem: string) => meus.filter((x) => x.viagem === viagem).sort((a, b) => a.coleta_inicio.localeCompare(b.coleta_inicio));
  const semQuemDirige = com('A atribuir');
  const falta = semQuemDirige.filter((x) => !x.repasse?.carga);
  const frete = meus.find((x) => x.name === f && ANTES_DA_SAIDA.includes(x.viagem ?? ''));
  return (
    <Tela>
      {!!f && erro !== FECHADO && <Voltar href={LISTA} texto="Voltar aos Fretes" />}
      <Titulo>{f ? 'Quem vai levar?' : 'Atribuir Frete'}</Titulo>
      <Aviso texto={erro} />
      {!lido && !erro && <Carregando oque={f ? 'Abrindo o Frete' : 'Buscando os Fretes que esperam quem dirige'}>{f ? <OssoPlaca><OssoDados n={3} /><OssoCampos n={2} /></OssoPlaca> : <OssoPlaca><OssoLinhas n={3} selo /></OssoPlaca>}</Carregando>}
      {!lido && !!erro && erro !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {!!lido && !f && <OsFretes falta={falta} repassados={semQuemDirige.filter((x) => x.repasse?.carga)} espera={com('Aguardando Motorista')} prontos={com('Atribuída')} />}
      {!!lido && !!f && (frete && lido.viagem ? (
        <Escolher key={f} frete={frete} v={lido.viagem} ler={ler} proximo={falta.some((x) => x !== frete)} />
      ) : (
        <Vazio titulo="Este Frete não espera quem dirige" texto="A Viagem já saiu, foi para outra pessoa ou foi cancelada.">
          <BotaoLink href={LISTA} texto="Ver os Fretes a atribuir" icone="users" />
        </Vazio>
      ))}
    </Tela>
  );
}

function OsFretes({ falta, repassados, espera, prontos }: Record<'falta' | 'repassados' | 'espera' | 'prontos', FreteFechado[]>) {
  return (
    <>
      {!falta.length && !espera.length && !repassados.length && (
        <Vazio titulo="Nenhum Frete para atribuir" texto="Quando um Frete seu precisar de Motorista, ele aparece aqui.">
          <BotaoLink href="/frete/mural" texto="Abrir o Mural" icone="search" />
        </Vazio>
      )}
      {!!falta.length && <Placa titulo="Escolha quem dirige"><Fretes quais={falta} icone="user" /></Placa>}
      {!!espera.length && <Placa titulo="Esperando resposta"><Fretes quais={espera} icone="hourglass" /></Placa>}
      {!!repassados.length && (
        <Placa titulo="Repasse sem TAC">
          <Texto apoio>{DO_REPASSE}</Texto>
          <Fretes quais={repassados} icone="package" />
        </Placa>
      )}
      {!!prontos.length && <Placa><Recolhido nivel={2} titulo={`Já atribuídos (${prontos.length})`}><Fretes quais={prontos} icone="check" tom="ok" /></Recolhido></Placa>}
      <LinkTexto href="/frete/motoristas" texto="Meus motoristas" />
    </>
  );
}

const COLUNAS = [['Trajeto', { flex: 3, minWidth: 0 }], ['Coleta até', { width: 150 }], ['Caminhão', { width: 170 }], ['Valor do frete', { width: 130, textAlign: 'right' }]] as const;

/** Uma linha por Frete, que abre a escolha ou, com o repasse publicado, a Carga dele. No computador, em tabela. */
function Fretes({ quais, icone, tom = 'aviso' }: { quais: FreteFechado[]; icone: NomeIcone; tom?: Tom }) {
  const abre = (f: FreteFechado): Href => (f.repasse?.carga ? { pathname: '/frete/carga', params: { c: f.repasse.carga } } : { pathname: LISTA, params: { f: f.name } });
  const resumo = (f: FreteFechado) => `Coleta até ${quando(f.coleta_fim)}. ${f.contratante_nome}. ${f.placas ? `Caminhão ${asPlacas(f.placas)}. ` : ''}${real(f.valor)}`;
  if (!useLargo()) return <Lista>{quais.map((f) => <LinhaLink key={f.name} icone={icone} tom={tom} titulo={f.rota} sub={resumo(f)} href={abre(f)} />)}</Lista>;
  const [trajeto, coleta, caminhao, valor] = COLUNAS.map(([, medida]) => medida);
  return (
    <View>
      <Colunas de={COLUNAS} />
      <View role="list">
        {quais.map((f) => (
          <View key={f.name} role="listitem">
            <Link href={abre(f)} asChild>
              <Pressable role="link" aria-label={`${f.rota}. ${resumo(f)}`} {...({ dataSet: { linha: '' } } as object)}>
                <View style={[e.linhaTabela, e.linhaDaTabela]}>
                  <View style={trajeto}>
                    <Text style={e.forte}>{f.rota}</Text>
                    <Text style={e.apoio}>{f.contratante_nome}</Text>
                  </View>
                  <Text style={[e.texto, coleta]}>{quando(f.coleta_fim)}</Text>
                  <Text style={[e.texto, caminhao]}>{asPlacas(f.placas)}</Text>
                  <Text style={[e.forte, e.numero, valor]}>{real(f.valor)}</Text>
                </View>
              </Pressable>
            </Link>
          </View>
        ))}
      </View>
    </View>
  );
}

/** O Frete e, ao lado, a escolha: a mesma placa da Viagem. */
function Escolher({ frete, v, ler, proximo }: { frete: FreteFechado; v: Viagem; ler: () => Promise<unknown>; proximo: boolean }) {
  const [de, para] = frete.rota.split(' para ');
  const titulo = v.situacao === 'A atribuir' ? 'Frete a atribuir' : 'O Frete';
  const placa = (
    <Placa viva titulo={titulo} ouvir={titulo} fala={`${v.situacao}. ${frete.rota}. Coleta de ${quando(frete.coleta_inicio)} até ${quando(frete.coleta_fim)}. ${real(frete.valor)}. Frete de ${frete.contratante_nome}.`}>
      <SeloDoFrete situacao={v.situacao} />
      <Valor viva>{real(frete.valor)}</Valor>
      <Trajeto viva de={{ nome: `Coleta em ${de}`, sub: `De ${quando(frete.coleta_inicio)} até ${quando(frete.coleta_fim)}` }} para={{ nome: `Entrega em ${para}` }} />
      <Texto viva>{`Frete de ${frete.contratante_nome}.`}</Texto>
    </Placa>
  );
  const escolha = (
    <>
      {frete.repasse?.carga ? (
        <Placa titulo="Repasse sem TAC">
          <Texto>{DO_REPASSE}</Texto>
          <BotaoLink secundario href={{ pathname: '/frete/carga', params: { c: frete.repasse.carga } }} texto="Ver o repasse publicado" icone="package" />
        </Placa>
      ) : <Atribuir naTela v={v} mudou={ler} />}
      {v.situacao !== 'A atribuir' && proximo && <BotaoLink secundario href={LISTA} texto="Atribuir o próximo Frete" icone="users" />}
      {!!frete.repasse?.pode && <LinkTexto href={{ pathname: '/frete/repasse', params: { f: frete.name } }} texto="Repassar a um TAC" />}
      <LinkTexto href={{ pathname: '/frete/viagem', params: { f: frete.name } }} texto="Abrir a Viagem" />
    </>
  );
  // No celular o Frete vem antes; no computador ele fica ao lado da escolha.
  // A árvore é a mesma nos dois: girar o tablet não apaga a escolha.
  return <Duas inverte><Coluna estreita>{placa}</Coluna><Coluna>{escolha}</Coluna></Duas>;
}
