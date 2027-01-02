// O Recebedor (#102, #127): abre o link do e-mail (c), entra com o CPF, diz o nome e confirma a entrega, com ou sem ressalva.
// Não há valor nem dados de quem leva nesta tela. API: rota.frete.recebedor (abrir, minhas, confirmar, aprovar, remover).
import { useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Bloco, Carregando, OssoDados, OssoPlaca } from '../../carregando';
import { Botao, Campo, useAcao } from '../../componentes';
import { asPlacas, FECHADO, quando } from '../../frete';
import { Aviso, botoes, BotaoLink, Dados, e, Lista, LinkTexto, Placa, Recolhido, Selo, Tela, Texto, Titulo, Vazio } from '../../pecas';
import { useNaVolta } from '../../reler';

const API = 'rota.frete.recebedor.';
type Entrega = {
  entrega: string; destinatario: string; nfe: number; rota: string; produto: string; placas: string; endereco: string; municipio: string; uf: string;
  janela_inicio: string; janela_fim: string; chegou_em?: string | null; situacao: 'A caminho' | 'Chegou' | 'Confirmada'; confirmada_em?: string | null; ressalva?: string | null;
};
type Minhas = {
  cadastros: { razao_social: string; situacao: 'Pendente' | 'Ativo' }[];
  entregas: Entrega[];
  equipe: { recebedor: string; razao_social: string; nome: string; situacao: 'Pendente' | 'Ativo'; sou_eu: boolean }[];
};
type Resposta = Minhas | { entrar: true } | { precisa_nome: true; destinatario: string };

export default function Entregas() {
  const { c } = useLocalSearchParams<{ c?: string }>();
  const [tela, setTela] = useState<Resposta>();
  const [nome, setNome] = useState('');
  const [recado, setRecado] = useState('');
  const [naoGravou, setNaoGravou] = useState(false);
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da resposta de uma ação

  const abrir = useCallback((comNome = '') => (c ? chamar(`${API}abrir`, { codigo: c, nome: comNome }) : chamar(`${API}minhas`)), [c]);
  const mostrar = (t: Resposta) => {
    vez.current++;
    setTela(t);
  };
  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const t = await abrir(); // sem o nome: ele só vai no Continuar
    if (esta === vez.current) setTela(t);
  }, [abrir]);
  const seguir = () => agir(async () => {
    if (nome.trim().length < 3) throw new Error('Escreva o seu nome.');
    mostrar(await abrir(nome));
  });
  const fazer = (acao: string, corpo: Record<string, unknown>) => agir(async () => {
    setRecado('');
    setNaoGravou(false);
    const nova: Resposta = await chamar(API + acao, corpo);
    mostrar(nova);
    if (acao !== 'confirmar') return;
    // Se um colega confirmou antes, ou o motorista já saiu, o servidor não grava a resposta e não dá erro.
    const dela = 'entregas' in nova ? nova.entregas.find((x) => x.entrega === corpo.entrega) : undefined;
    const gravou = dela?.situacao === 'Confirmada' && (dela.ressalva ?? '') === String(corpo.ressalva ?? '').trim();
    if (gravou) setRecado('Entrega confirmada. Quem leva a carga já foi avisado.');
    else setNaoGravou(true);
  });
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(ler));

  if (erro === FECHADO) return <Tela estreita><Titulo>Entregas para receber</Titulo><Aviso texto={erro} /></Tela>;
  const minhas = !!tela && 'entregas' in tela ? tela : undefined;
  const parou = !tela && !!erro;
  return (
    <Tela estreita>
      <Titulo>Entregas para receber</Titulo>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={recado} />
      <Aviso tom="aviso" texto={naoGravou ? 'A sua resposta não foi gravada: esta entrega já tinha sido confirmada ou encerrada. Se a carga chegou com problema, fale com quem mandou.' : ''} />
      {!tela && !erro && <Carregando oque="Abrindo as entregas"><OssoPlaca><OssoDados n={4} /><Bloco /></OssoPlaca></Carregando>}
      {parou && (
        <>
          <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />
          {!!c && <LinkTexto href="/frete/entrega" texto="Ver as entregas que eu já recebo" />}
        </>
      )}
      {!!tela && !minhas && !!c && <PorQue />}
      {((parou && !c) || (!!tela && 'entrar' in tela)) && (
        <Placa titulo="Entre para ver a entrega">
          <Texto>Entre com o seu CPF e o código que mandamos por e-mail. Depois, você volta para a entrega.</Texto>
          <BotaoLink href={{ pathname: '/entrar', params: { entrega: c ?? '' } }} texto="Entrar" />
        </Placa>
      )}
      {!!tela && 'precisa_nome' in tela && (
        <Placa titulo="Quem vai receber?">
          <Texto>{`Você vai confirmar as entregas de ${tela.destinatario}. O seu nome fica no comprovante.`}</Texto>
          <Campo e={botoes} rotulo="Seu nome" valor={nome} mudar={setNome} autoCapitalize="words" maxLength={140} />
          <Botao e={botoes} texto="Continuar" ocupado={ocupado} acao={seguir} />
        </Placa>
      )}
      {!!minhas && <Minhas t={minhas} ocupado={ocupado} fazer={fazer} />}
      {!!minhas && !!c && <PorQue />}
    </Tela>
  );
}

/** Para quem nunca ouviu falar do app. */
const APP = 'Uma Empresa usa este app para acompanhar a carga da coleta até a entrega. O seu e-mail está na nota fiscal da mercadoria, como o de quem recebe.';
const PROVA = 'A sua resposta fica como prova da entrega. Você não instala nada e não paga nada. Se preferir, assine só o canhoto.';
const PorQue = () => (
  <Placa titulo="Por que recebi este link?" fala={`${APP} ${PROVA}`}>
    <Texto>{APP}</Texto>
    <Texto>{PROVA}</Texto>
  </Placa>
);

const ORDEM = { Chegou: 0, 'A caminho': 1, Confirmada: 2 };

function Minhas({ t, ocupado, fazer }: { t: Minhas; ocupado: boolean; fazer: (acao: string, corpo: Record<string, unknown>) => void }) {
  const [antes] = useState(() => new Set(t.entregas.filter((x) => x.situacao === 'Confirmada').map((x) => x.entrega))); // a que a pessoa acaba de confirmar fica à vista
  const aVista = t.entregas.filter((x) => !antes.has(x.entrega)).sort((a, b) => ORDEM[a.situacao] - ORDEM[b.situacao]);
  const recolhidas = t.entregas.filter((x) => antes.has(x.entrega));
  const abertas = aVista.filter((x) => x.situacao !== 'Confirmada').length;
  const equipe = [...t.equipe].sort((a, b) => Number(b.situacao === 'Pendente') - Number(a.situacao === 'Pendente')); // quem espera a aprovação, primeiro
  const uma = (x: Entrega, i: number) => (
    <UmaEntrega key={x.entrega} x={x} principal={i === 0} varias={abertas > 1} ocupado={ocupado} confirmar={(ressalva) => fazer('confirmar', { entrega: x.entrega, ressalva })} />
  );
  return (
    <>
      {t.cadastros.filter((x) => x.situacao === 'Pendente').map((x) => (
        <Aviso key={x.razao_social} tom="aviso" texto={`Seu pedido para receber por ${x.razao_social} espera aprovação. O app avisa por e-mail. Enquanto isso, assine o canhoto.`} />
      ))}
      {!t.cadastros.length && !t.equipe.length && (
        <Vazio titulo="Nenhuma entrega para você" texto="Você ainda não recebe por nenhum destinatário. O cadastro começa pelo link que o app manda ao e-mail da nota fiscal." />
      )}
      {t.cadastros.some((x) => x.situacao === 'Ativo') && !aVista.length && <Vazio titulo="Nenhuma carga a caminho agora" texto="Quando o caminhão sair para a entrega, ela aparece aqui." />}
      {aVista.map(uma)}
      {!!recolhidas.length && <Recolhido nivel={2} titulo={`Já confirmadas (${recolhidas.length})`}>{recolhidas.map(uma)}</Recolhido>}
      {!!t.equipe.length && (
        <Placa titulo="Quem recebe">
          <Lista>
            {equipe.map((r, i) => (
              <View key={r.recebedor} role="article" aria-label={r.nome} style={{ gap: 10 }}>
                <Texto>{`${r.nome}, por ${r.razao_social}: ${r.situacao === 'Pendente' ? 'espera a sua aprovação' : r.sou_eu ? 'você' : 'confirma entregas'}.`}</Texto>
                {r.situacao === 'Pendente' && <Botao e={botoes} secundario={!!abertas || i > 0} texto={`Aprovar ${r.nome}`} ocupado={ocupado} acao={() => fazer('aprovar', { recebedor: r.recebedor })} />}
                {!r.sou_eu && <Botao e={botoes} secundario texto={`${r.situacao === 'Pendente' ? 'Recusar' : 'Remover'} ${r.nome}`} ocupado={ocupado} acao={() => fazer('remover', { recebedor: r.recebedor })} />}
              </View>
            ))}
          </Lista>
        </Placa>
      )}
    </>
  );
}

const DaEntrega = ({ x }: { x: Entrega }) =>
  x.situacao === 'Confirmada' ? <Selo texto={x.ressalva ? 'Confirmada com ressalva' : 'Confirmada'} tom={x.ressalva ? 'aviso' : 'ok'} icone={x.ressalva ? 'triangle-alert' : undefined} />
  : x.situacao === 'Chegou' ? <Selo texto="O caminhão chegou" tom="info" icone="map-pin" />
  : <Selo texto="A caminho" tom="info" icone="truck" />;

/** `principal`: a primeira da tela tem o botão cheio. `varias`: o leitor de tela diz de qual NF-e é cada botão. */
function UmaEntrega({ x, principal, varias, ocupado, confirmar }: { x: Entrega; principal: boolean; varias: boolean; ocupado: boolean; confirmar: (ressalva?: string) => void }) {
  const [ressalva, setRessalva] = useState('');
  const [comRessalva, setComRessalva] = useState(false);
  const [conferindo, setConferindo] = useState(false); // o primeiro toque pergunta: a confirmação não se desfaz
  const nome = (texto: string) => (varias ? `${texto}, NF-e ${x.nfe}` : undefined);
  return (
    <View role="article" aria-label={`NF-e ${x.nfe}`} style={e.pilha}>
      <Placa titulo={`Entrega em ${x.municipio}/${x.uf}`} ouvir={`Entrega em ${x.municipio}/${x.uf}, NF-e ${x.nfe}`} fala={`Entrega em ${x.municipio}/${x.uf}. ${x.produto}, de ${x.rota}. ${x.confirmada_em ? `Confirmada em ${quando(x.confirmada_em)}, ${x.ressalva ? `com ressalva: ${x.ressalva}` : 'sem ressalva'}.` : x.chegou_em ? `O caminhão chegou em ${quando(x.chegou_em)}.` : `Previsão: de ${quando(x.janela_inicio)} a ${quando(x.janela_fim)}.`}`}>
        <DaEntrega x={x} />
        <Dados
          linhas={[
            ['Carga', x.produto], ['Trajeto', x.rota], ['NF-e', String(x.nfe)], ['Para', x.destinatario], ['Local', `${x.endereco}, ${x.municipio}/${x.uf}`], ['Caminhão', asPlacas(x.placas)],
            ['Previsão', `de ${quando(x.janela_inicio)} a ${quando(x.janela_fim)}`],
            ...(x.chegou_em ? [['Chegou', quando(x.chegou_em)] as [string, string]] : []),
            ...(x.confirmada_em ? [['Confirmada', `${quando(x.confirmada_em)}, ${x.ressalva ? `com ressalva: ${x.ressalva}` : 'sem ressalva'}`] as [string, string]] : []),
          ]}
        />
      </Placa>
      {x.situacao !== 'Confirmada' && (
        <Placa titulo="Como a carga chegou?">
          {conferindo ? <Text role="alert" style={e.forte}>{`Chegou tudo certo? Você confirma que recebeu ${x.produto}, NF-e ${x.nfe}, sem falta e sem dano. A confirmação não se desfaz.`}</Text>
            : <Texto>Confirme só depois de conferir a carga. A confirmação não se desfaz.</Texto>}
          {conferindo ? (
            <>
              <Botao e={botoes} secundario={!principal} icone="circle-check" texto="Confirmar o recebimento" nome={nome('Confirmar o recebimento')} ocupado={ocupado} acao={() => confirmar()} />
              <Botao e={botoes} secundario texto="Voltar" nome={nome('Voltar')} ocupado={ocupado} acao={() => setConferindo(false)} />
            </>
          ) : !comRessalva ? (
            <>
              <Botao e={botoes} secundario={!principal} icone="circle-check" texto="Recebi sem ressalva" nome={nome('Recebi sem ressalva')} ocupado={ocupado} acao={() => setConferindo(true)} />
              <Botao e={botoes} secundario icone="triangle-alert" texto="Recebi com ressalva" nome={nome('Recebi com ressalva')} ocupado={ocupado} acao={() => setComRessalva(true)} />
              <Texto apoio>Ressalva é o que você anota quando falta carga ou algo chega com problema.</Texto>
            </>
          ) : (
            <>
              <Campo e={botoes} rotulo="O que faltou ou chegou com problema" valor={ressalva} mudar={setRessalva} linhas maxLength={500} />
              {ressalva.trim().length >= 3 && <Botao e={botoes} secundario={!principal} texto="Confirmar com esta ressalva" nome={nome('Confirmar com esta ressalva')} ocupado={ocupado} acao={() => confirmar(ressalva)} />}
              <Botao e={botoes} secundario texto="Voltar" nome={nome('Voltar')} acao={() => setComRessalva(false)} />
            </>
          )}
        </Placa>
      )}
    </View>
  );
}
