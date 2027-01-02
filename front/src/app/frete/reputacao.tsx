// Ver a própria Reputação, avaliar o outro lado e contestar (#120, #127): a média primeiro, depois o que falta avaliar.
// API: rota.frete.avaliacao. (rota/frete/test_reputacao.py)
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, Osso, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao, Campo, useAcao } from '../../componentes';
import { FECHADO, quando, type Reputacao } from '../../frete';
import { Aviso, botoes, Coluna, Duas, e, Lista, LinkTexto, Placa, Selo, Tela, Texto, Titulo } from '../../pecas';
import { useNaVolta } from '../../reler';
import { MinhaMedia } from '../../reputacao';

const API = 'rota.frete.avaliacao.';
type Falta = { frete: string; lado: string; rota: string; outro_lado: string; criterios: Record<string, string>; ate: string };
type Contestavel = {
  sobre: string;
  name: string;
  rota: string;
  contestar_ate: string;
  pode_contestar: boolean;
  contestacao: { situacao: 'Aberta' | 'Mantida' | 'Retirada'; decidir_ate: string; resposta: string | null } | null;
  notas?: Record<string, number>;
  motivo?: string;
  conta?: boolean;
};
type Minha = { reputacoes: Reputacao[]; a_avaliar: Falta[]; recebidas: Contestavel[]; culpas: Contestavel[] };
type Pedir = (metodo: string, dados: Record<string, unknown>, depois: string) => Promise<void>;

export default function MinhaReputacao() {
  const [tela, setTela] = useState<Minha>();
  const [recado, setRecado] = useState('');
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da resposta de uma ação
  const pedir: Pedir = async (metodo, dados, depois) => {
    setRecado('');
    const t = await chamar(API + metodo, dados);
    vez.current++;
    setTela(t);
    setRecado(depois);
  };
  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const t = await chamar(`${API}minha`);
    if (esta === vez.current) setTela(t);
  }, []);
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(ler));

  if (erro === FECHADO) return <Tela estreita><Titulo>Reputação</Titulo><Aviso texto={erro} /></Tela>;
  const contestaveis = tela ? [...tela.recebidas, ...tela.culpas].filter((x) => x.pode_contestar).length : 0;
  const um = (x: Contestavel, texto: string) => <Item key={x.name} x={x} texto={texto} varios={contestaveis > 1} pedir={pedir} />;
  return (
    <Tela>
      <Titulo>Reputação</Titulo>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={recado} />
      {!tela && !erro && <Carregando oque="Buscando a sua Reputação"><OssoPlaca><Osso l="56%" a={50} /></OssoPlaca><OssoPlaca><OssoLinhas n={2} /></OssoPlaca></Carregando>}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!tela && (
        <Duas>
          <Coluna>
            {tela.reputacoes.map((r) => <MinhaMedia key={r.lado} r={r} />)}
            <Placa titulo="Falta você avaliar">
              {tela.a_avaliar.length ? (
                <Lista>{tela.a_avaliar.map((f, i) => <Avaliar principal={i === 0} key={f.frete + f.lado} f={f} varios={tela.a_avaliar.length > 1} pedir={pedir} />)}</Lista>
              ) : <Texto>Nenhum Frete para avaliar agora.</Texto>}
              <Texto apoio>O outro lado só vê a sua nota depois de também avaliar você, ou quando o prazo acaba. A nota não muda depois de enviada. Quem leva a Carga avalia depois de marcar o pagamento final.</Texto>
            </Placa>
          </Coluna>
          <Coluna>
            {!!tela.culpas.length && (
              <Placa titulo="Cancelamentos com a culpa em você">
                <Lista>{tela.culpas.map((x) => um(x, `Motivo que o outro lado deu: ${x.motivo}. ${x.conta ? 'Conta na sua Reputação.' : 'Não está contando na sua Reputação.'}`))}</Lista>
              </Placa>
            )}
            {!!tela.recebidas.length && (
              <Placa titulo="Avaliações que você recebeu">
                <Lista>{tela.recebidas.map((x) => um(x, Object.entries(x.notas!).map(([c, n]) => `${c}: ${n}`).join('. ')))}</Lista>
              </Placa>
            )}
            <Placa titulo="Como a Reputação funciona">
              <Texto>É o que os outros veem antes de fechar um Frete com você. O app só soma as notas e tira a média, de 5 em 5 avaliações. Ela não bloqueia ninguém, não tira da busca nem muda a ordem.</Texto>
              <Texto>Se você não concordar com uma nota ou com a culpa num cancelamento, conteste: uma pessoa da plataforma responde.</Texto>
            </Placa>
            <LinkTexto href="/frete/fretes" texto="Meus Fretes" />
          </Coluna>
        </Duas>
      )}
    </Tela>
  );
}

/** `varios`: com mais de um na tela, o leitor de tela diz de quem é cada botão. */
function Avaliar({ f, principal, varios, pedir }: { f: Falta; principal: boolean; varios: boolean; pedir: Pedir }) {
  const [notas, setNotas] = useState<Record<string, number>>({});
  const { erro, ocupado, agir } = useAcao();
  const completo = Object.keys(f.criterios).every((c) => notas[c]);
  return (
    <View role="article" aria-label={`Avaliar ${f.outro_lado}, Frete de ${f.rota}, até ${quando(f.ate)}`} style={{ gap: 14 }}>
      <View>
        <Text style={e.forte}>{f.outro_lado}</Text>
        <Texto apoio>{`Frete de ${f.rota}. Avalie até ${quando(f.ate)}.`}</Texto>
      </View>
      {Object.entries(f.criterios).map(([campo, rotulo]) => (
        <View key={campo} role="radiogroup" aria-label={rotulo} style={{ gap: 8 }}>
          <Text style={e.texto}>{`${rotulo} (1 é ruim, 5 é ótimo)`}</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {[1, 2, 3, 4, 5].map((n) => (
              <Pressable key={n} role="radio" aria-label={`${rotulo}: ${n}`} aria-checked={notas[campo] === n} onPress={() => setNotas({ ...notas, [campo]: n })}
                style={[botoes.opcao, notas[campo] === n && botoes.marcada, { flexGrow: 1, flexBasis: 48, padding: 0, alignItems: 'center' }]}>
                <Text style={e.forte}>{n}</Text>
              </Pressable>
            ))}
          </View>
        </View>
      ))}
      <Aviso texto={erro} />
      {completo && <Botao e={botoes} secundario={!principal} texto="Enviar avaliação" nome={varios ? `Enviar avaliação, ${f.outro_lado}, Frete de ${f.rota}, até ${quando(f.ate)}` : undefined} ocupado={ocupado} acao={() => agir(() => pedir('avaliar', { frete: f.frete, notas }, 'Avaliação enviada.'))} />}
    </View>
  );
}

/** Uma avaliação recebida ou a culpa num cancelamento, com a contestação. */
function Item({ x, texto, varios, pedir }: { x: Contestavel; texto: string; varios: boolean; pedir: Pedir }) {
  const [aberto, setAberto] = useState(false);
  const [relato, setRelato] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const c = x.contestacao;
  const oQue = x.notas ? 'Avaliação' : 'Cancelamento';
  const nome = (botao: string) => (varios ? `${botao}, ${oQue.toLowerCase()} de ${x.rota}, até ${quando(x.contestar_ate)}` : undefined);
  return (
    <View role="article" aria-label={`${oQue}: ${x.rota}`} style={{ gap: 10 }}>
      <Text style={e.forte}>{x.rota}</Text>
      {c?.situacao === 'Aberta' && <Selo texto="Em análise" tom="aviso" />}
      {c?.situacao === 'Retirada' && <Selo texto="Contestação aceita" tom="ok" />}
      {c?.situacao === 'Mantida' && <Selo texto="Mantida" tom="neutro" />}
      <Texto>{texto}</Texto>
      {c?.situacao === 'Aberta' && <Texto apoio>{`Contestação enviada. Não conta enquanto a plataforma não decide, até ${quando(c.decidir_ate)}.`}</Texto>}
      {!!c && c.situacao !== 'Aberta' && <Texto apoio>{`${c.situacao === 'Retirada' ? 'A plataforma aceitou a sua contestação: não conta mais.' : 'A plataforma manteve.'} ${c.resposta ?? ''}`}</Texto>}
      {x.pode_contestar && <Texto apoio>{`Você pode contestar até ${quando(x.contestar_ate)}.`}</Texto>}
      {x.pode_contestar && !aberto && <Botao e={botoes} secundario texto="Contestar" nome={nome('Contestar')} acao={() => setAberto(true)} />}
      {x.pode_contestar && aberto && (
        <>
          <Campo e={botoes} rotulo="O que aconteceu" ajuda="Só a plataforma lê este texto." valor={relato} mudar={setRelato} linhas />
          <Aviso texto={erro} />
          <Botao e={botoes} secundario texto="Enviar contestação" nome={nome('Enviar contestação')} ocupado={ocupado} acao={() => agir(() => pedir('contestar', { sobre: x.sobre, registro: x.name, texto: relato }, 'Contestação enviada.'))} />
        </>
      )}
    </View>
  );
}
