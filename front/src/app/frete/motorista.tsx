// O Motorista (#112): abre o link do convite, aceita, informa a CNH e responde às Viagens. Aqui não há valor nenhum.
// API: rota.nucleo.motorista (abrir_convite, aceitar, deixar) e rota.frete.atribuicao (minhas, responder).
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { DaAgenda } from '../../agenda';
import { chamar } from '../../api';
import { Carregando, OssoPlaca, OssoTrajeto } from '../../carregando';
import { FormularioDaCnh, type Cnh } from '../../cnh';
import { Botao, Escolha, useAcao } from '../../componentes';
import { asPlacas, FECHADO, quando, quilometros, type Agenda } from '../../frete';
import { Aviso, BotaoLink, botoes, Dados, daEscolha, e, LinhaLink, LinkTexto, Lista, Placa, Recolhido, Selo, SeloDoFrete, Tela, Texto, Titulo, Trajeto, Vazio } from '../../pecas';
import { useAoVoltar } from '../../reler';
import { porque } from '../../mensagem';

const NUCLEO = 'rota.nucleo.motorista.';
const FRETE = 'rota.frete.atribuicao.';
type DaViagem = {
  name: string; frete: string; situacao: string; responder_ate?: string | null; rota: string; placas: string; dono: string;
  coleta_inicio: string; coleta_fim: string; entrega_inicio: string; entrega_fim: string; distancia_km: number; empregado: boolean;
};
type Minhas = {
  viagens: DaViagem[]; dirijo_para: { name: string; dono: string; empregado: boolean }[];
  cnh?: { situacao: string; texto: string; cnh?: Cnh | null } | null; agenda?: Agenda & { viagem: string };
  recusas: { name: string; motivo: string; quando: string; rota: string }[]; dias_da_recusa: number;
};
// rota.frete.atribuicao.MOTIVOS: só do empregado, e sem pedir detalhe.
const MOTIVOS = { Saúde: 'Saúde', Descanso: 'Descanso', Documento: 'Documento', Outro: 'Outro' };
type Convite = { entrar: true } | { dono: string; nome: string; empregado: boolean };


export default function Motorista() {
  const { convite: codigo } = useLocalSearchParams<{ convite?: string }>();
  const { replace } = useRouter();
  const [convite, setConvite] = useState<Convite>();
  const [tela, setTela] = useState<Minhas>();
  const [falhou, setFalhou] = useState('');
  const [respostas, setRespostas] = useState(0); // o que ele acabou de responder aparece aberto
  const [aceitou, setAceitou] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const vez = useRef(0); // só vale a última resposta do servidor

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lido = await (codigo ? chamar(`${NUCLEO}abrir_convite`, { codigo }) : chamar(`${FRETE}minhas`));
      if (minha !== vez.current) return;
      setFalhou('');
      if (codigo) setConvite(lido);
      else setTela((antes) => ({ ...lido, agenda: antes?.agenda })); // a conta da agenda só vem na resposta do Aceitar
    } catch (motivo) {
      if (minha !== vez.current) return;
      const { message } = motivo as Error;
      setFalhou(message);
      if (message === FECHADO) setTela(undefined);
    }
  }, [codigo]);
  useAoVoltar(ler);
  const mostrar = (nova: Minhas) => {
    vez.current++;
    setTela(nova);
  };
  const aceitar = () =>
    agir(async () => {
      await chamar(`${NUCLEO}aceitar`, { codigo });
      vez.current++;
      setConvite(undefined);
      replace('/frete/motorista');
    });
  const responder = (viagem: string, aceita: 0 | 1, motivo?: string) =>
    agir(async () => {
      setAceitou(false);
      try {
        const nova: Minhas = await chamar(`${FRETE}responder`, { viagem, ...(motivo && { motivo }), aceita });
        if (motivo) setRespostas((n) => n + 1);
        setAceitou(!!aceita && !nova.agenda); // a agenda barrou: a resposta vem sem erro, e a Viagem continua esperando
        mostrar(nova);
      } catch (recusa) {
        await ler(); // o prazo pode ter passado: a tela fica com o que vale agora, e o motivo em cima
        // O servidor manda atualizar a tela, e ela já está atualizada.
        throw /não vale mais/.test(porque(recusa)) ? new Error('Esta Viagem não espera mais a sua resposta: o prazo venceu ou quem mandou mudou a escolha.') : recusa;
      }
    });
  const deixar = (motorista: string) => agir(async () => { await chamar(`${NUCLEO}deixar`, { motorista }); mostrar(await chamar(`${FRETE}minhas`)); });

  const fechado = falhou === FECHADO;
  const novas = (tela?.viagens ?? []).filter((x) => x.situacao === 'Aguardando Motorista').sort((a, b) => a.responder_ate!.localeCompare(b.responder_ate!));
  const suas = (tela?.viagens ?? []).filter((x) => x.situacao !== 'Aguardando Motorista');
  const faltaCnh = !!tela?.cnh && tela.cnh.situacao !== 'Em ordem';
  return (
    <Tela estreita>
      <Titulo>Motorista</Titulo>
      <Aviso texto={erro || falhou} />
      <Aviso tom="ok" texto={aceitou && !erro ? 'Viagem aceita. Ela está em Suas Viagens.' : ''} />
      {!tela && !convite && !falhou && <Carregando oque={codigo ? 'Abrindo o convite' : 'Buscando as suas Viagens'}><OssoPlaca><OssoTrajeto /></OssoPlaca></Carregando>}
      {!tela && !convite && !!falhou && !fechado && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={ler} />}
      {!!convite && !fechado && <ConviteDaFrota convite={convite} codigo={codigo} ocupado={ocupado} aceitar={aceitar} />}
      {!!tela && (
        <>
          {novas.map((x, i) => (
            <ViagemNova key={x.name} x={x} primeira={i === 0} varias={novas.length > 1} faltaCnh={faltaCnh} agenda={tela.agenda?.viagem === x.name ? tela.agenda : undefined} dias={tela.dias_da_recusa} ocupado={ocupado} responder={responder} />
          ))}
          {faltaCnh && (
            <Placa titulo="CNH">
              <Aviso tom="aviso" texto={`${tela.cnh!.situacao}. ${tela.cnh!.texto}`} />
              <View><FormularioDaCnh cnh={tela.cnh!.cnh} depois={(cnh: Minhas['cnh']) => mostrar({ ...tela, cnh })} /></View>
            </Placa>
          )}
          {!tela.dirijo_para.length && <Vazio titulo="Você ainda não dirige para ninguém" texto="O cadastro começa pelo link do convite, que chega no seu e-mail." />}
          {!!tela.dirijo_para.length && !tela.viagens.length && <Vazio titulo="Nenhuma Viagem para você agora" texto="O app avisa por e-mail quando houver." />}
          {!!suas.length && <Placa titulo="Suas Viagens"><Lista>{suas.map((x) => <SuaViagem key={x.name} x={x} varias={suas.length > 1} />)}</Lista></Placa>}
          {!!tela.recusas?.length && (
            <Placa>
              <Recolhido key={respostas} nivel={2} titulo="Você disse que não podia ir" aberto={!!respostas}>
                <Lista>{tela.recusas.map((r) => <Texto key={r.name}>{`${r.rota}, em ${quando(r.quando)}. Motivo: ${r.motivo}. A resposta é apagada depois de ${tela.dias_da_recusa} dias.`}</Texto>)}</Lista>
              </Recolhido>
            </Placa>
          )}
          {!!tela.dirijo_para.length && (
            <Placa titulo="Dirijo para">
              <Lista>
                {tela.dirijo_para.map((d) => (
                  <View key={d.name} role="article" aria-label={d.dono} style={{ gap: 10 }}>
                    <Texto>{`${d.dono}${d.empregado ? '. Você está marcado como motorista empregado.' : ''}`}</Texto>
                    <Botao e={botoes} secundario texto={`Deixar de dirigir para ${d.dono}`} ocupado={ocupado} acao={() => deixar(d.name)} />
                  </View>
                ))}
                <LinhaLink icone="map-pin" titulo="Localização no trajeto" href="/frete/localizacao" />
              </Lista>
            </Placa>
          )}
        </>
      )}
    </Tela>
  );
}

/** O link do e-mail: quem convidou, o que muda para quem aceita e um botão. */
function ConviteDaFrota({ convite, codigo, ocupado, aceitar }: { convite: Convite; codigo?: string; ocupado: boolean; aceitar: () => void }) {
  if ('entrar' in convite)
    return (
      <Placa titulo="Convite para dirigir">
        <Texto>Entre com o seu CPF e o código que mandamos por e-mail. Depois, você volta para o convite.</Texto>
        <BotaoLink href={{ pathname: '/entrar', params: { convite: codigo! } }} texto="Entrar" />
      </Placa>
    );
  return (
    <Placa titulo="Convite para dirigir">
      <Texto>{`${convite.dono} convidou você, ${convite.nome}, para dirigir. Você vê a rota, os horários e as Paradas de cada Viagem, e registra a chegada e a saída. Você não emite Nota, e o valor do Frete não aparece para você.`}</Texto>
      {convite.empregado && (
        <Aviso tom="info" texto={`${convite.dono} marcou você como motorista empregado: a jornada segue a CLT, e você não fecha Frete com ela como Caminhoneiro. Só ela, você e a nossa equipe veem esta marca.`} />
      )}
      <Botao e={botoes} icone="check" texto="Aceitar o convite" ocupado={ocupado} acao={aceitar} />
      <Texto apoio>Se você não conhece quem convidou, feche esta tela.</Texto>
    </Placa>
  );
}

const pontos = (x: DaViagem) => {
  const [de, para] = x.rota.split(' para ');
  return {
    de: { nome: `Coleta em ${de}`, sub: `De ${quando(x.coleta_inicio)} até ${quando(x.coleta_fim)}` },
    para: { nome: `Entrega em ${para}`, sub: `De ${quando(x.entrega_inicio)} até ${quando(x.entrega_fim)}` },
  };
};

type Nova = { x: DaViagem; primeira: boolean; varias: boolean; faltaCnh: boolean; agenda?: Agenda; dias: number; ocupado: boolean; responder: (viagem: string, aceita: 0 | 1, motivo?: string) => Promise<unknown> };
/** A Viagem que espera a resposta dele por 2 horas: aceitar e recusar ficam juntos, do mesmo tamanho. */
function ViagemNova({ x, primeira, varias, faltaCnh, agenda, dias, ocupado, responder }: Nova) {
  const [naoVai, setNaoVai] = useState<{ motivo?: string }>();
  const [falta, setFalta] = useState('');
  const nome = (texto: string) => (varias ? `${texto}, ${x.rota}, coleta em ${quando(x.coleta_inicio)}` : undefined);
  // Sem a CNH em ordem o servidor recusa o aceite: o botão cheio é o de conferir a CNH.
  const botao = (texto: string, acao: () => unknown, secundario = faltaCnh) => <Botao e={botoes} secundario={secundario || !primeira} texto={texto} nome={nome(texto)} ocupado={ocupado} acao={acao} />;
  const ate = `Responda até ${quando(x.responder_ate!)}`;
  const { de, para } = pontos(x);
  const enviar = () => (naoVai?.motivo ? responder(x.name, 0, naoVai.motivo) : setFalta('Escolha o motivo.'));
  return (
    <View role="article" aria-label={nome('Viagem nova') ?? `Viagem nova: ${x.rota}`}>
      <Placa titulo="Viagem nova para você" ouvir={nome('Viagem nova')} fala={`Viagem nova para você. ${x.rota}. Coleta até ${quando(x.coleta_fim)}. Entrega até ${quando(x.entrega_fim)}. Caminhão ${asPlacas(x.placas)}. ${ate}.`}>
        <Selo texto={ate} tom="aviso" />
        <Trajeto de={de} para={para} />
        <Dados linhas={[['Quem mandou', x.dono], ['Caminhão', asPlacas(x.placas)], ['Distância', quilometros(x.distancia_km)]]} />
        <Texto apoio>{`Sem resposta até lá, a Viagem volta para ${x.dono}.${x.empregado ? '' : ' Recusar não conta contra você.'}`}</Texto>
        {faltaCnh && <Aviso tom="aviso" texto="Para aceitar, a sua CNH precisa estar em ordem. Ela está logo abaixo." />}
        {!!agenda && (
          <DaAgenda carga="" agenda={agenda} mudou={() => responder(x.name, 1)} veiculo={null} reboques={[]} troca enviar={(pedido) => chamar(`${FRETE}pedir_revisao`, { viagem: x.name, pedido })} />
        )}
        {!naoVai && (
          <>
            <Texto apoio>Ao aceitar, a Empresa que contratou este Frete pode ver o seu telefone até o fim da Viagem.</Texto>
            {botao(x.empregado ? 'Confirmar' : 'Aceitar a Viagem', () => responder(x.name, 1))}
            {x.empregado ? botao('Não posso ir', () => setNaoVai({}), true) : botao('Recusar', () => responder(x.name, 0), true)}
          </>
        )}
        {!!naoVai && (
          <>
            <Escolha e={daEscolha} rotulo="Por que você não pode ir?" opcoes={MOTIVOS} valor={naoVai.motivo} mudar={(motivo) => { setNaoVai({ motivo }); setFalta(''); }} />
            <Texto apoio>{`Só o Gestor de ${x.dono} lê o motivo, no app, e ele é apagado em ${dias} dias. Não precisa dar detalhe.`}</Texto>
            <Aviso texto={falta} />
            {botao('Enviar a resposta', enviar)}
            {botao('Voltar', () => { setNaoVai(undefined); setFalta(''); }, true)}
          </>
        )}
      </Placa>
    </View>
  );
}

/** A Viagem que já é dele. */
function SuaViagem({ x, varias }: { x: DaViagem; varias: boolean }) {
  return (
    <View role="article" aria-label={x.rota} style={{ gap: 6 }}>
      <View style={e.entre}>
        <Text style={[e.forte, e.divideLinha]}>{x.rota}</Text>
        <SeloDoFrete situacao={x.situacao} />
      </View>
      <Texto apoio>{`Para ${x.dono}. Caminhão ${asPlacas(x.placas)}.`}</Texto>
      <Texto apoio>{`Coleta de ${quando(x.coleta_inicio)} até ${quando(x.coleta_fim)}.`}</Texto>
      <Texto apoio>{`Entrega de ${quando(x.entrega_inicio)} até ${quando(x.entrega_fim)}.`}</Texto>
      <LinkTexto href={{ pathname: '/frete/viagem', params: { f: x.frete } }} texto="Abrir a Viagem" nome={varias ? `Abrir a Viagem, ${x.rota}, coleta em ${quando(x.coleta_inicio)}` : undefined} />
    </View>
  );
}
