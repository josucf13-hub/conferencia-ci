// As Ocorrências de uma Viagem (#109): abrir com foto, também sem sinal; dizer que o caminhão seguiu; e, na Viagem parada, o que a
// Empresa escolhe, a conta do trecho, o acordo por avaria e o recurso. API: rota.frete.ocorrencia.
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';
import { Linking, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Bloco, Carregando, OssoLinhas, OssoPlaca } from '../../carregando';
import { abrir as verArquivo } from '../../compartilhar';
import { Botao, Campo, Escolha, Resumo, useAcao } from '../../componentes';
import { dinheiro } from '../../dinheiro';
import { Foto } from '../../foto';
import { dia, FECHADO, quando, real } from '../../frete';
import { lerPosicao } from '../../onde-estou';
import { paraEnviar } from '../../ponto';
import { Aviso, BotaoLink, botoes, Coluna, daEscolha, Duas, e, LinkTexto, Placa, Selo, Situacao, Tela, Texto, Titulo, Vazio, Voltar } from '../../pecas';
import { marca, semSinal, subir, type Recusaram } from '../../rascunho';
import { remover } from '../../rascunho-guardado';
import { ORecurso, type Recurso } from '../../recurso';
import { Recusado, REGISTRO_GUARDADO } from '../../sem-sinal';
import { aoVoltarOSinal } from '../../sinal';
import { Trecho, type Conta } from '../../trecho';
import { abrirViagem, ANDANDO, guardarOcorrencia, guardarRetomada, paraAViagem, sha256, TIPOS_DE_OCORRENCIA, type Viagem } from '../../viagem';

const API = 'rota.frete.ocorrencia.';
type Lado = 'Contratante' | 'Contratado';
type Ocorrencia = {
  name: string; tipo: string; lado: Lado; parada?: string | null; hora: string; offline?: 0 | 1; motivos?: string | null; descricao: string; boletim?: string | null;
  situacao: 'Aberta' | 'Encerrada'; interrompeu: 0 | 1; retomada_em?: string | null; caminho?: string | null; resolucao?: string | null; encerrada_em?: string | null; foto: boolean;
  parada_agora: boolean; pode_escolher: boolean; pode_encerrar: boolean; pede_boletim: boolean;
  // Quem só dirige (#112) não recebe nada daqui para baixo.
  conta?: Conta | null; acordo?: { situacao: 'Proposto' | 'Acordado' | 'Recusado'; valor: number; proposto_por: Lado; acordado_em?: string | null } | null;
  recusa?: ACarga | null; // #111
  pode_transbordar?: boolean; transbordo?: string | null; // #110: a Carga que leva o restante
  responder_ate?: string | null; pode_reabrir?: boolean; // #127: até quando responder ao aviso de Ocorrência sem movimento
  pode_propor?: boolean; pode_responder?: boolean; espera_o_adiantamento_desde?: string | null;
};
/** A carga recusada na entrega (#111): o destino dela, sem valor. O da devolução está na Carga dela. */
type ACarga = {
  recusaram: Recusaram; situacao: 'Com a Empresa' | 'Oferta feita' | 'Com a plataforma' | 'Com destino' | 'Recebida' | 'Cancelada'; responder_ate?: string | null;
  destino?: string | null; cep?: string | null; uf?: string | null; municipio?: string | null; endereco?: string | null;
  pode_devolver: boolean; pode_indicar: boolean; primeiro: boolean; devolucao?: string | null; convite?: string | null; falta?: string | null; falta_o_insucesso: boolean;
};
type Dados = {
  frete: string; viagem: string; situacao: string; externo: boolean; repasse?: boolean; lado: Lado; so_dirijo: boolean; decide: boolean; pode_abrir: boolean; pode_retomar: boolean; pode_trocar?: boolean; carga?: string | null;
  o_que_fazer: string[]; ocorrencias: Ocorrencia[]; recurso?: Recurso | null;
};
type Pedir = (metodo: string, dados?: Record<string, unknown>) => Promise<void>;

export default function Ocorrencias() {
  const { f: frete, p: parada } = useLocalSearchParams<{ f: string; p?: string }>();
  const [v, setV] = useState<Viagem | null>();
  const [tela, setTela] = useState<Dados>();
  const [recusado, setRecusado] = useState<{ id: string; motivo: string }>();
  const [abrindo, setAbrindo] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const ler = useCallback(async () => {
    const { erro: motivo, recusado: id } = await subir(); // o que ficou guardado vai antes: a tela já volta com ele
    setRecusado(id ? { id, motivo: motivo! } : undefined);
    setV(await abrirViagem(frete)); // sem sinal, a cópia do aparelho: quem está na estrada abre assim mesmo
    setTela(await chamar(API + 'ver', { frete }).catch((e: unknown) => { if (!semSinal(e)) throw e; }));
  }, [frete]);
  useFocusEffect(useCallback(() => {
    void agir(ler);
    return aoVoltarOSinal(() => void agir(ler));
  }, [agir, ler]));
  const pedir: Pedir = (metodo, dados = {}) => agir(async () => { setTela(await chamar(API + metodo, dados)); });
  const seguiu = () => agir(async () => { await guardarRetomada(v!.name); await ler(); });

  const soAqui = v?.ocorrencias?.filter((o) => !o.name) ?? [];
  const podeAbrir = !!v && (tela ? tela.pode_abrir : v.dirijo);
  // Quem dirige retoma também sem sinal; o dono que não está no caminhão, só pelo servidor.
  const podeRetomar = tela ? tela.pode_retomar : !!v?.dirijo && v.situacao === 'Interrompida';
  const volta = <Voltar href={{ pathname: '/frete/viagem', params: v?.dirijo ? {} : { f: frete } }} texto="Voltar para a Viagem" />;
  if (abrindo && v)
    return (
      <Tela estreita>
        <Nova v={v} parada={parada} levando={v.dirijo} depois={async () => { setAbrindo(false); await agir(ler); }} voltar={() => setAbrindo(false)} />
      </Tela>
    );
  if (erro === FECHADO && !tela)
    return (
      <Tela>
        <Titulo>Ocorrências</Titulo>
        <Aviso texto={erro} />
      </Tela>
    );
  const todas = tela?.ocorrencias ?? [];
  const [abertas, encerradas] = [todas.filter((o) => o.situacao === 'Aberta'), todas.filter((o) => o.situacao !== 'Aberta')];
  // Um botão cheio só: quem está parado diz que seguiu; senão, a Ocorrência que espera uma decisão desta pessoa; senão, abrir uma.
  const daVez = podeRetomar ? undefined : [...abertas, ...encerradas].find(esperaDecisao)?.name;
  const uma = (o: Ocorrencia) => <Uma key={o.name} o={o} principal={o.name === daVez} tela={tela!} v={v} ocupado={ocupado} pedir={pedir} />;
  const temAgora = !!tela?.o_que_fazer.length || podeRetomar || podeAbrir || !!tela?.pode_trocar;
  return (
    <Tela>
      {volta}
      <Titulo>Ocorrências</Titulo>
      {!!v && <Situacao viva situacao={v.situacao} texto={`${v.rota}. Viagem: ${v.situacao}.`} />}
      <Aviso texto={erro} />
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => void agir(ler)} />}
      {!!recusado && <Recusado key={recusado.id} texto={`Um registro guardado foi recusado: ${recusado.motivo}`} botao="Apagar o registro recusado" ocupado={ocupado} apagar={() => void agir(() => remover(recusado.id).then(ler))} />}
      {!recusado && !!soAqui.length && <Aviso tom="aviso" texto={REGISTRO_GUARDADO} />}
      {v === undefined && !erro && <Carregando oque="Buscando as Ocorrências desta Viagem"><OssoPlaca><Bloco /></OssoPlaca><OssoPlaca><OssoLinhas n={2} selo /></OssoPlaca></Carregando>}
      <Duas>
        {temAgora && (
          <Coluna estreita>
            <Placa titulo={tela?.o_que_fazer.length ? 'O que fazer agora' : undefined}>
              {tela?.o_que_fazer.map((x) => <Texto key={x}>{x}</Texto>)}
              {podeRetomar && <Botao e={botoes} texto="O caminhão seguiu viagem" ocupado={ocupado} acao={() => void (v!.dirijo ? seguiu() : pedir('retomar', { viagem: v!.name }))} />}
              {tela?.pode_trocar && <LinkTexto href={tela.externo ? { pathname: '/frete/externo', params: { f: tela.frete } } : { pathname: '/frete/carga', params: { c: tela.carga! } }} texto="Seguir com outro caminhão seu" />}
              {podeAbrir && <Botao e={botoes} secundario={podeRetomar || !!daVez} icone="triangle-alert" texto="Abrir uma Ocorrência" ocupado={ocupado} acao={() => setAbrindo(true)} />}
            </Placa>
          </Coluna>
        )}
        <Coluna>
          {!!soAqui.length && <Placa>{soAqui.map((o) => <Texto key={o.hora + o.tipo}>{`${o.tipo}, ${quando(o.hora)}: guardada neste aparelho.`}</Texto>)}</Placa>}
          {!!tela && !todas.length && !soAqui.length && <Vazio titulo="Nenhuma Ocorrência nesta Viagem" texto="Se algo acontecer com o caminhão ou com a carga, conte aqui." />}
          {abertas.map(uma)}
          {!!tela?.recurso && (tela.recurso.pode || !!tela.recurso.pedido || !!tela.recurso.do_outro) && <Placa><ORecurso frete={tela.frete} r={tela.recurso} depois={ler} /></Placa>}
          {encerradas.map(uma)}
        </Coluna>
      </Duas>
    </Tela>
  );
}

/** A vez é desta pessoa: escolher o caminho da Viagem parada, responder ao valor ou dar destino à carga recusada. */
const esperaDecisao = (o: Ocorrencia) => o.pode_escolher || !!o.pode_responder || !!o.recusa?.pode_devolver || !!o.recusa?.pode_indicar;

const RECUSA = 'Recusa';
const PARE = 'O caminhão está andando. Pare em local seguro para registrar.';

/** O que aconteceu, onde e com foto. Quem dirige registra pela fila do aparelho, com a hora e o lugar; os outros, direto. */
function Nova({ v, parada, levando, depois, voltar }: { v: Viagem; parada?: string; levando: boolean; depois: () => Promise<void>; voltar: () => void }) {
  const [tipo, setTipo] = useState('');
  const [onde, setOnde] = useState(parada ?? '');
  const [descricao, setDescricao] = useState('');
  const [boletim, setBoletim] = useState('');
  const [recusaram, setRecusaram] = useState<Recusaram>();
  const [fotografando, setFotografando] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const recusa = tipo === RECUSA;
  const entrega = v.paradas.find((p) => p.tipo === 'Entrega' && p.situacao === 'Chegou'); // só se recusa a carga no portão
  const registrar = async (foto?: string) => {
    const hora = marca();
    const dados = { viagem: v.name, tipo, descricao: descricao.trim(), parada: (recusa ? entrega?.parada : onde) || undefined, ...(recusa ? { recusaram } : {}), boletim: (tipo === ROUBO && boletim.trim()) || undefined, foto };
    if (levando) {
      const l = await lerPosicao().catch(() => undefined);
      if ((l?.velocidade ?? 0) > ANDANDO) throw new Error(PARE);
      await guardarOcorrencia({ ...dados, posicao: l ? paraEnviar(l) : null }, hora);
    } else await chamar(API + 'abrir', { ...dados, foto_hash: foto && (await sha256(foto)), id_local: `${hora.execucao}-${hora.corrido}` });
    await depois();
  };
  if (fotografando)
    return (
      <Placa titulo="Foto do que aconteceu">
        <Foto pedido="Fotografe o que aconteceu, de perto e de longe o bastante para entender." aoTirar={registrar} cancelar={() => setFotografando(false)} />
      </Placa>
    );
  const lugares = Object.fromEntries([['', 'Na estrada'], ...v.paradas.map((p) => [p.parada, `${p.tipo} em ${p.municipio}/${p.uf}`])]);
  const falta = !tipo || !descricao.trim() || (recusa && (!entrega || !recusaram));
  return (
    <>
      <Titulo>Abrir uma Ocorrência</Titulo>
      {['Acidente', ROUBO].includes(tipo) && <Socorro />}
      <Placa>
        <Escolha e={daEscolha} rotulo="O que aconteceu?" opcoes={Object.fromEntries(TIPOS_DE_OCORRENCIA.map((t) => [t, t]))} valor={tipo} mudar={setTipo} />
        {['Avaria', 'Falta'].includes(tipo) && <Aviso tom="info" titulo="O frete não muda sozinho" texto="Valor de avaria ou de falta, só com o acordo dos dois lados, escrito no app." />}
        {!recusa ? <Escolha e={daEscolha} rotulo="Onde foi?" opcoes={lugares} valor={onde} mudar={setOnde} /> : entrega ? (
          <>
            <Escolha e={daEscolha} rotulo="O que recusaram?" opcoes={{ Total: 'Toda a carga', Parcial: 'Só uma parte' }} valor={recusaram} mudar={(x) => setRecusaram(x as Recusaram)} />
            <Texto apoio>{`${v.carga ? 'A Empresa diz para onde a carga vai. Espere: o caminhão só é liberado com esse destino, e a espera conta para a Estadia.' : 'Depois de registrar, diga aqui onde a carga vai ficar.'}${recusaram === 'Parcial' ? ' A parte recebida você comprova como sempre.' : ''}`}</Texto>
          </>
        ) : <Aviso tom="aviso" texto="Toque antes em Cheguei na entrega. A recusa se registra lá." />}
        <Campo e={botoes} rotulo="Conte o que aconteceu" valor={descricao} mudar={setDescricao} linhas maxLength={2000} autoCapitalize="sentences" />
        {tipo === ROUBO && levando && <Campo e={botoes} rotulo="Número do boletim de ocorrência, se já tiver" valor={boletim} mudar={setBoletim} maxLength={60} />}
        {levando && paraAViagem(v, tipo) && <Aviso tom="aviso" titulo="A Viagem fica parada." texto="Se o caminhão seguir, avise aqui. Se não, quem contratou escolhe o que fazer, e você recebe o que já fez." />}
        <Aviso texto={erro} />
        <Botao e={botoes} icone="camera" texto="Continuar para a foto" ocupado={ocupado || falta} acao={() => setFotografando(true)} />
        <Botao e={botoes} secundario texto="Registrar sem foto" ocupado={ocupado || falta} acao={() => void agir(() => registrar())} />
        <Botao e={botoes} secundario texto="Voltar" ocupado={ocupado} acao={voltar} />
      </Placa>
    </>
  );
}

const ROUBO = 'Roubo ou furto';

/** Em cima da lista de tipos, à vista assim que a pessoa diz que foi acidente ou roubo. */
const Socorro = () => (
  <View role="group" aria-label="Socorro" style={{ gap: 10 }}>
    <Aviso titulo="Saia de perto do perigo" texto="Antes de mexer no app, ligue." />
    <View style={{ flexDirection: 'row', gap: 10 }}>
      {[['190', 'Polícia'], ['192', 'feridos']].map(([numero, quem]) => (
        <View key={numero} style={{ flex: 1, minWidth: 0 }}>
          <Botao e={botoes} perigo texto={`Ligar ${numero}, ${quem}`} acao={() => void Linking.openURL(`tel:${numero}`)} />
        </View>
      ))}
    </View>
  </View>
);

function Uma({ o, principal, tela, v, ocupado, pedir }: { o: Ocorrencia; principal: boolean; tela: Dados; v?: Viagem | null; ocupado: boolean; pedir: Pedir }) {
  const [texto, setTexto] = useState('');
  const [boletim, setBoletim] = useState('');
  const local = v?.paradas.find((p) => p.parada === o.parada);
  const quem = tela.externo ? 'por você' : o.lado === tela.lado ? 'pelo seu lado' : o.lado === 'Contratante' ? 'pela Empresa' : 'por quem leva a carga';
  const desta = (t: string) => ({ texto: t, nome: tela.ocorrencias.length > 1 ? `${t}, ${o.tipo} de ${quando(o.hora)}` : undefined }); // o mesmo botão aparece nas outras
  return (
    <View role="article" aria-label={`Ocorrência: ${o.tipo}`}>
      <Placa titulo={`${o.tipo}: ${o.situacao.toLowerCase()}`} ao_lado={<Selo texto={o.parada_agora ? 'Viagem parada' : o.situacao} tom={o.parada_agora ? 'erro' : o.situacao === 'Aberta' ? 'aviso' : 'neutro'} />}>
        <Texto apoio>{`${quando(o.hora)}, ${local ? `${local.tipo.toLowerCase()} em ${local.municipio}/${local.uf}` : 'na estrada'}. Registrada ${quem}.${o.motivos ? ` ${o.motivos}.` : ''}`}</Texto>
        <Texto>{o.descricao}</Texto>
        {!!o.responder_ate && (
          <>
            <Text role="status" style={e.texto}>{`Esta Ocorrência está sem movimento. Se ninguém responder até ${dia(o.responder_ate)}, a nossa equipe pode encerrá-la como sem solução registrada. Isto não diz quem tem razão, não muda nenhum valor e não conta na Reputação.`}</Text>
            <Botao e={botoes} secundario {...desta('Ainda não foi resolvida')} ocupado={ocupado} acao={() => void pedir('ainda_aberta', { ocorrencia: o.name })} />
          </>
        )}
        {!!o.boletim && <Resumo e={e} rotulo="Boletim de ocorrência" valor={o.boletim} />}
        {o.foto && <VerFoto nome={o.name} botao={desta('Ver a foto')} />}
        {!!o.retomada_em && <Texto apoio>{`O caminhão seguiu em ${quando(o.retomada_em)}.`}</Texto>}
        {!!o.espera_o_adiantamento_desde && <Texto apoio>{`O adiantamento está vencido desde ${quando(o.espera_o_adiantamento_desde)}: quem espera por ele não tem culpa do atraso.`}</Texto>}
        {o.pede_boletim && (
          <>
            <Campo e={botoes} rotulo="Número do boletim de ocorrência" valor={boletim} mudar={setBoletim} maxLength={60} />
            <Botao e={botoes} secundario {...desta('Guardar o boletim')} ocupado={ocupado || !boletim.trim()} acao={() => void pedir('informar_boletim', { ocorrencia: o.name, boletim })} />
          </>
        )}
        {o.parada_agora && !o.pode_escolher && <Text role="status" style={e.texto}>{tela.lado === 'Contratado' ? 'A Empresa que contratou escolhe o que fazer com a Viagem parada.' : 'Só o Gestor da Empresa escolhe o que fazer com a Viagem parada.'}</Text>}
        {o.pode_escolher && <Escolher o={o} principal={principal} tela={tela} ocupado={ocupado} pedir={pedir} />}
        {!!o.recusa && <Recusada o={o} r={o.recusa} principal={principal && !o.pode_escolher} tela={tela} ocupado={ocupado} pedir={pedir} />}
        {o.pode_transbordar && (
          <LinkTexto href={{ pathname: '/frete/publicar', params: { transbordo: o.name } }} texto="Passar a carga a outro transportador (Transbordo)" />
        )}
        {!!o.transbordo && <LinkTexto href={{ pathname: '/frete/carga', params: { c: o.transbordo } }} {...desta('Ver o Frete do restante da carga')} />}
        {!!o.caminho && <Resumo e={e} rotulo="O que foi escolhido" valor={o.caminho === 'Cancelamento' ? 'Cancelar o Frete' : 'Terminar com o que foi feito'} />}
        {!!o.conta && <Trecho conta={o.conta} />}
        <Acordo o={o} principal={principal && !o.pode_escolher && !o.recusa} desta={desta} tela={tela} ocupado={ocupado} pedir={pedir} />
        {!!o.resolucao && <Resumo e={e} rotulo="Resolução" valor={o.resolucao} />}
        {o.pode_reabrir && <Botao e={botoes} secundario {...desta('Reabrir a Ocorrência')} ocupado={ocupado} acao={() => void pedir('reabrir', { ocorrencia: o.name })} />}
        {!!o.conta && <LinkTexto href="/frete/pagamentos" {...desta('Ver em Pagamentos')} />}
        {o.pode_encerrar && (
          <>
            <Campo e={botoes} rotulo="Como foi resolvida" valor={texto} mudar={setTexto} linhas maxLength={2000} autoCapitalize="sentences" />
            <Botao e={botoes} secundario {...desta('Encerrar a Ocorrência')} ocupado={ocupado || !texto.trim()} acao={() => void pedir('encerrar', { ocorrencia: o.name, resolucao: texto })} />
          </>
        )}
      </Placa>
    </View>
  );
}

/** Para onde vai a carga recusada (#111): de volta num Frete novo, oferecido antes a quem a trouxe, ou a outro lugar. */
function Recusada({ o, r, principal, tela, ocupado, pedir }: { o: Ocorrencia; r: ACarga; principal: boolean; tela: Dados; ocupado: boolean; pedir: Pedir }) {
  const [lugar, setLugar] = useState({ cep: '', uf: '', municipio: '', endereco: '' });
  const [indicando, setIndicando] = useState(false);
  const campo = (nome: keyof typeof lugar, rotulo: string, mais = {}) => <Campo e={botoes} rotulo={rotulo} valor={lugar[nome]} mudar={(x) => setLugar({ ...lugar, [nome]: x })} {...mais} />;
  const espera = {
    'Com a Empresa': `Espera a resposta da Empresa${r.responder_ate ? `, até ${quando(r.responder_ate)}` : ''}.`,
    'Oferta feita': 'A devolução foi oferecida, e ainda não tem quem leve.',
    'Com a plataforma': 'A Empresa não respondeu no prazo. A nossa equipe cuida do caso, e a Empresa ainda pode responder.',
    'Com destino': r.destino === 'Outro lugar' ? `Vai para ${r.endereco}, ${r.municipio}/${r.uf}.` : r.destino === 'Devolução' ? 'Volta com quem a trouxe, num Frete novo.' : 'Volta com outro caminhão, num Frete novo.',
    Recebida: 'Quem recebe mudou de ideia e assinou: a carga foi entregue.', Cancelada: 'O Frete foi cancelado.',
  }[r.situacao];
  return (
    <>
      <Resumo e={e} rotulo="O que recusaram" valor={r.recusaram === 'Total' ? 'Toda a carga' : 'Só uma parte'} />
      <Resumo e={e} rotulo="Destino da carga recusada" valor={tela.externo && r.situacao === 'Com a Empresa' ? 'Diga onde ela vai ficar.' : espera} />
      <Aviso tom="aviso" texto={r.falta ?? ''} />
      {r.falta_o_insucesso && tela.lado === 'Contratado' && !tela.so_dirijo && <Texto apoio>Quem emitiu o CT-e registra o insucesso na entrega: abra a Nota e toque em Insucesso na entrega.</Texto>}
      {!!r.devolucao && <LinkTexto href={{ pathname: '/frete/carga', params: { c: r.devolucao } }} texto={r.convite && tela.lado === 'Contratado' ? 'Ver a oferta de devolução e responder' : 'Ver o Frete da devolução'} />}
      {r.pode_devolver && (
        <BotaoLink href={{ pathname: '/frete/publicar', params: { devolucao: o.name } }} secundario={!principal || indicando} texto={r.primeiro ? 'Pagar a devolução e oferecer a quem trouxe a carga' : 'Mandar outro caminhão buscar a carga'} />
      )}
      {r.pode_indicar && (!indicando ? <Botao e={botoes} secundario texto="Indicar outro lugar para deixar a carga" ocupado={ocupado} acao={() => setIndicando(true)} /> : (
        <>
          {campo('cep', 'CEP do lugar', { formato: 'cep' })}
          {campo('municipio', 'Município do lugar')}
          {campo('uf', 'UF do lugar', { maxLength: 2, autoCapitalize: 'characters' })}
          {campo('endereco', 'Endereço e quem recebe', { maxLength: 140 })}
          <Texto apoio>
            {tela.externo ? 'Se o lugar fica em outro município, a carga precisa de um MDF-e novo para seguir. O app diz o que fazer e não prende o caminhão.'
              : 'Se o lugar fica em outro município, o caminhão só sai com um MDF-e novo da mesma Nota. Combine com quem leva o que muda no valor.'}
          </Texto>
          <Botao e={botoes} secundario={!principal} texto="Confirmar o lugar" ocupado={ocupado || Object.values(lugar).some((x) => !x.trim())} acao={() => void pedir('onde_deixar', { ocorrencia: o.name, ...lugar })} />
        </>
      ))}
    </>
  );
}

/** Os caminhos da Viagem parada. O terceiro, seguir, é de quem está com o caminhão. */
function Escolher({ o, principal, tela, ocupado, pedir }: { o: Ocorrencia; principal: boolean; tela: Dados; ocupado: boolean; pedir: Pedir }) {
  const [confirmando, setConfirmando] = useState(false);
  return (
    <>
      <Text role="heading" aria-level={3} style={e.forte}>O que fazer com a Viagem parada?</Text>
      <Texto apoio>Se o caminhão puder seguir, espere: quem dirige avisa aqui. Se não puder, escolha um destes caminhos.</Texto>
      {/* No repasse (#114), terminar o Frete do Caminhoneiro devolve a Viagem à Transportadora, que põe outro caminhão (#110). */}
      {tela.repasse && <Texto apoio>Este Frete é um repasse. Ao terminar, a sua Viagem volta para “A atribuir”: ponha um caminhão seu ou repasse a outro Caminhoneiro para levar o restante.</Texto>}
      {!confirmando ? <Botao e={botoes} secundario={!principal} texto="Terminar com o que foi feito" ocupado={ocupado} acao={() => setConfirmando(true)} /> : (
        <>
          <Text role="alert" style={e.texto}>{`O Frete conclui${tela.externo ? ' com' : ', e quem leva recebe'} as entregas feitas e o trecho rodado, por km. O app mostra a conta, e você não consegue desfazer. Quer mesmo terminar?`}</Text>
          <Botao e={botoes} secundario={!principal} texto="Sim, terminar a Viagem" ocupado={ocupado} acao={() => void pedir('concluir_parcial', { ocorrencia: o.name })} />
          <Botao e={botoes} secundario texto="Voltar" ocupado={ocupado} acao={() => setConfirmando(false)} />
        </>
      )}
      <LinkTexto href={{ pathname: '/frete/cancelar', params: { f: tela.frete } }} texto={tela.externo ? 'Cancelar o Frete' : 'Cancelar o Frete e pagar também a volta ou o novo destino'} />
    </>
  );
}

/** Avaria e falta: só com o acordo dos dois lados, e nunca descontada do frete. */
function Acordo({ o, principal, desta, tela, ocupado, pedir }: { o: Ocorrencia; principal: boolean; desta: (t: string) => { texto: string; nome?: string }; tela: Dados; ocupado: boolean; pedir: Pedir }) {
  const [valor, setValor] = useState('');
  const a = o.acordo;
  if (!a && !o.pode_propor) return null;
  const reais = Number(dinheiro(valor));
  return (
    <>
      <Text role="heading" aria-level={3} style={e.forte}>Valor a acertar</Text>
      <Texto apoio>Vale só o que os dois lados aceitarem. Quem levou paga por fora: nada sai do frete.</Texto>
      {a?.situacao === 'Proposto' && <Text role="status" style={e.texto}>{`${a.proposto_por === tela.lado ? 'Você propôs' : 'O outro lado propôs'} ${real(a.valor)}. ${o.pode_responder ? 'Você aceita?' : 'Falta a resposta.'}`}</Text>}
      {a?.situacao === 'Acordado' && <Text role="status" style={e.texto}>{`Acordo registrado em ${quando(a.acordado_em!)}: ${real(a.valor)}.`}</Text>}
      {a?.situacao === 'Recusado' && <Text role="status" style={e.texto}>{`Proposta de ${real(a.valor)} recusada.`}</Text>}
      {o.pode_responder && (
        <>
          <Botao e={botoes} secundario={!principal} {...desta(`Aceitar ${real(a!.valor)}`)} ocupado={ocupado} acao={() => void pedir('responder', { ocorrencia: o.name, aceito: 1, valor: a!.valor })} />
          <Botao e={botoes} secundario {...desta('Recusar')} ocupado={ocupado} acao={() => void pedir('responder', { ocorrencia: o.name, aceito: 0, valor: a!.valor })} />
        </>
      )}
      {o.pode_propor && (
        <>
          <Campo e={botoes} rotulo="Valor que você propõe (R$)" formato="dinheiro" valor={valor} mudar={setValor} />
          <Botao e={botoes} secundario {...desta('Propor este valor')} ocupado={ocupado || !(reais > 0)} acao={() => void pedir('propor', { ocorrencia: o.name, valor: reais }).then(() => setValor(''))} />
        </>
      )}
    </>
  );
}

function VerFoto({ nome, botao }: { nome: string; botao: { texto: string; nome?: string } }) {
  const { erro, ocupado, agir } = useAcao();
  return (
    <>
      <Botao e={botoes} secundario icone="camera" {...botao} ocupado={ocupado} acao={() => void agir(() => verArquivo(`/api/method/${API}foto?ocorrencia=${nome}`, `${nome}.jpg`, 'image/jpeg'))} />
      <Aviso texto={erro} />
    </>
  );
}
