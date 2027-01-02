import { Link, type Href } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoLinhas, OssoPlaca } from '../../carregando';
import { ACancelar, AEncerrar, falta } from '../../ciot';
import { Botao } from '../../componentes';
import { AEmitir } from '../../estadia';
import { FECHADO, quando, real, type FreteFechado } from '../../frete';
import { Icone } from '../../icone';
import { Aviso, botoes, BotaoLink, Coluna, Duas, e, Lista, LinkTexto, Placa, Recolhido, SeloDoFrete, Tela, Texto, Titulo, Vazio } from '../../pecas';
import { oQuePede, terminou } from '../../pendencias';
import { useAoVoltar } from '../../reler';
import { cor } from '../../tema';
import { porque } from '../../mensagem';

type Candidatura = { name: string; carga: string; situacao: string; rota: string; valor: number; aberta: boolean };

/** Meus Fretes (#95, #127): primeiro o que pede ação, depois os que andam; os que terminaram e as Candidaturas ficam recolhidos, ao lado no computador. */
export default function MeusFretes() {
  const [tela, setTela] = useState<{ fretes: FreteFechado[]; candidaturas: Candidatura[]; antigos?: number }>();
  const [erro, setErro] = useState('');
  const vez = useRef(0); // vale só a resposta do último pedido
  const todos = useRef<0 | 1>(0); // 1 depois de pedir os antigos
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lida = await chamar('rota.frete.contratacao.meus', todos.current ? { todos: 1 } : undefined);
      if (minha !== vez.current) return;
      setTela(lida);
      setErro('');
    } catch (motivo) {
      if (minha !== vez.current) return;
      setErro(porque(motivo));
      if (porque(motivo) === FECHADO) setTela(undefined); // desligado: só o aviso
    }
  }, []);
  useAoVoltar(ler);

  const fretes = tela?.fretes ?? [];
  const pedem = fretes.filter((f) => oQuePede(f));
  const andam = fretes.filter((f) => !oQuePede(f) && !terminou(f));
  const terminados = fretes.filter((f) => !oQuePede(f) && terminou(f));
  const convite = pedem.find((f) => f.situacao === 'Convidado'); // o primeiro tem o botão cheio, e só ele
  const lista = (quais: FreteFechado[]) => <Lista>{quais.map((f) => <UmFrete key={f.name} f={f} cheio={f === convite} ler={ler} />)}</Lista>;
  const vazia = !fretes.length && !tela?.antigos;
  const daEsquerda = vazia || !!pedem.length || !!andam.length;
  return (
    <Tela>
      <Titulo>Meus Fretes</Titulo>
      <Aviso texto={erro} />
      {!tela && !erro && <Carregando oque="Buscando os seus Fretes"><OssoPlaca><OssoLinhas n={3} selo /></OssoPlaca></Carregando>}
      {!tela && !!erro && erro !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {!!tela && (
        <Duas>
          {daEsquerda && (
            <Coluna>
              {vazia && (
                <Vazio titulo="Você ainda não tem Frete nem convite" texto="Quando um Frete fechar, a coleta, a Viagem e o que falta aparecem aqui.">
                  <BotaoLink href="/frete/mural" texto="Abrir o Mural" icone="search" />
                </Vazio>
              )}
              {!!pedem.length && <Placa titulo="Precisa de você">{lista(pedem)}</Placa>}
              {!!andam.length && <Placa titulo="Em andamento">{lista(andam)}</Placa>}
            </Coluna>
          )}
          {(!!terminados.length || !!tela.antigos || !!tela.candidaturas.length) && (
            <Coluna estreita={daEsquerda}>
              {!!terminados.length && <Placa><Recolhido nivel={2} titulo={`Terminados (${terminados.length})`}>{lista(terminados)}</Recolhido></Placa>}
              {!!tela.antigos && <Botao e={botoes} secundario texto={`Ver os mais antigos (${tela.antigos})`} acao={() => { todos.current = 1; return ler(); }} />}
              {!!tela.candidaturas.length && (
                <Placa>
                  <Recolhido nivel={2} titulo={`Minhas candidaturas (${tela.candidaturas.length})`} aberto={!fretes.length || tela.candidaturas.some((c) => c.situacao === 'Enviada')}>
                    <Lista>
                      {tela.candidaturas.map((c) => (
                        <View key={c.name} role="article" aria-label={`Candidatura ${c.name}`} style={{ gap: 6 }}>
                          <Cabeca rota={c.rota} situacao={c.situacao} valor={c.valor} href={c.aberta || c.situacao === 'Escolhida' ? { pathname: '/frete/carga', params: { c: c.carga } } : undefined} />
                        </View>
                      ))}
                    </Lista>
                  </Recolhido>
                </Placa>
              )}
            </Coluna>
          )}
        </Duas>
      )}
      {!!tela && (
        <View style={e.entre}>
          <LinkTexto href="/frete/pagamentos" texto="Ver os pagamentos" />
          {!!fretes.length && <LinkTexto href="/frete/mural" texto="Abrir o Mural" />}
        </View>
      )}
    </Tela>
  );
}

/** A rota, que abre a Carga, com a situação e o valor. */
const Cabeca = ({ rota, situacao, valor, href }: { rota: string; situacao: string; valor: number; href?: Href }) => (
  <>
    <View style={e.entre}>
      <View style={e.divideLinha}>{href ? <LinkTexto href={href} texto={rota} nome={`${rota}: ${situacao}`} /> : <Texto>{rota}</Texto>}</View>
      <SeloDoFrete situacao={situacao} />
    </View>
    <Texto>{`${real(valor)}.`}</Texto>
  </>
);

/** Um por convite, com a rota no nome: o BotaoLink de pecas.tsx não recebe nome. */
const Responder = ({ f, cheio }: { f: FreteFechado; cheio: boolean }) => (
  <Link href={{ pathname: '/frete/carga', params: { c: f.carga } }} asChild>
    <Pressable role="link" aria-label={`Responder ao convite, ${f.rota}`} style={cheio ? botoes.botao : botoes.botaoSecundario}>
      <Icone nome="file-check" tamanho={22} cor={cheio ? cor.sobreAcao : cor.tinta} />
      <Text style={cheio ? botoes.textoBotao : botoes.textoSecundario}>Responder ao convite</Text>
    </Pressable>
  </Link>
);

function UmFrete({ f, cheio, ler }: { f: FreteFechado; cheio: boolean; ler: () => Promise<unknown> }) {
  const contrata = f.lado === 'Contratante';
  // A Carga de um convite que caiu, ou que foi para outro, não abre mais para quem não ficou com ela.
  const abre = contrata || f.situacao !== 'Cancelado';
  const pede = oQuePede(f);
  const daViagem = ['Contratado', 'Em execução', 'Cancelamento pendente', 'Concluído'].includes(f.situacao);
  const aAtribuir = f.lado === 'Contratado' && f.viagem === 'A atribuir' && f.situacao !== 'Cancelamento pendente' && !f.repasse?.carga;
  const daAbertura = aAtribuir ? 'Escolher quem dirige' : 'Abrir a Viagem';
  const doCancelamento = f.cancelamento ? 'Ver o cancelamento' : 'Cancelar o Frete';
  return (
    <View role="article" aria-label={`Frete ${f.name}`} style={{ gap: 8 }}>
      <Cabeca rota={f.rota} situacao={f.situacao} valor={f.valor} href={!f.carga ? { pathname: '/frete/externo', params: { f: f.name } } : abre ? { pathname: '/frete/carga', params: { c: f.carga } } : undefined} />
      <Texto apoio>
        {`${contrata ? `Com ${f.contratado.nome}` : `De ${f.contratante_nome}${f.carga ? '' : ' (Frete externo)'}`}. ${
          f.situacao === 'Convidado' ? `Convite até ${quando(f.convite_vence_em!)}.` : f.motivo_do_cancelamento ? `${f.motivo_do_cancelamento}.` : `Coleta até ${quando(f.coleta_fim)}.`
        }`}
      </Texto>
      {!!pede && <Aviso tom="aviso" texto={pede.texto} />}
      {!!f.faltam.length && pede?.texto !== falta(f.faltam) && <Aviso tom="aviso" texto={falta(f.faltam)} />}
      {!f.carga && f.piso > f.valor && <Aviso tom="aviso" texto={`Abaixo do piso da ANTT, de ${real(f.piso)}.`} />}
      {f.situacao === 'Convidado' && !contrata && <Responder f={f} cheio={cheio} />}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 24 }}>
        {daViagem && <LinkTexto href={{ pathname: aAtribuir ? '/frete/atribuir' : '/frete/viagem', params: { f: f.name } }} texto={daAbertura} nome={`${daAbertura}, ${f.rota}`} />}
        {(f.cancelamento || ['Contratado', 'Em execução'].includes(f.situacao)) && (
          <LinkTexto href={{ pathname: '/frete/cancelar', params: { f: f.name } }} texto={doCancelamento} nome={`${doCancelamento}, ${f.rota}`} />
        )}
        {!!f.despesas_de && <LinkTexto href={{ pathname: '/frete/despesas', params: { v: f.despesas_de, f: f.name } }} texto="Despesas da Viagem" nome={`Despesas da Viagem, ${f.rota}`} />}
      </View>
      {f.estadias_a_emitir?.map((x) => <AEmitir key={x.nota} {...x} />)}
      <ACancelar frete={f.name} ciots={f.a_cancelar ?? []} depois={ler} />
      <AEncerrar frete={f.name} ciots={f.a_encerrar} entregue={f.situacao === 'Concluído'} cancelado={f.situacao === 'Cancelado'} externo={!f.carga} depois={ler} />
    </View>
  );
}
