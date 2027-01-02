import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { isSpeakingAsync } from 'expo-speech';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Atribuir } from '../../atribuir';
import { Carregando, OssoDados, OssoPlaca, OssoTrajeto } from '../../carregando';
import { abrir } from '../../compartilhar';
import { ConviteDoRecebedor, QuemRecebeu, type Quem } from '../../comprovante';
import { CampoCidade } from '../../cidade';
import { Botao, useAcao } from '../../componentes';
import { AberturasDoDacte, MostrarNaFiscalizacao } from '../../dacte';
import { CaminhaoDividido, DaDividida } from '../../dividida';
import { CapacidadeDaParada, EstadiaDaParada } from '../../estadia';
import { Foto } from '../../foto';
import { asPlacas, avisoDoFuso, quando } from '../../frete';
import { DoRepasse } from '../../repasse';
import { acertar, mudouOTexto } from '../../localizacao';
import { OndeEsta, Previsao } from '../../onde-esta';
import { acompanhar, lerPosicao } from '../../onde-estou';
import { Aviso, botoes, BotaoLink, Coluna, Duas, e, LinhaDoTempo, LinhaLink, LinkTexto, Lista, Placa, Segurar, Situacao, Tela, Texto, Titulo, Vazio, type Passo } from '../../pecas';
import { paraEnviar, recente, type Leitura } from '../../ponto';
import { NoMapa } from '../../ponto-da-parada';
import { Ouvir } from '../../ouvir';
import { marca, subir, type Marca } from '../../rascunho';
import { remover } from '../../rascunho-guardado';
import { Recusado, REGISTRO_GUARDADO } from '../../sem-sinal';
import { aoVoltarOSinal } from '../../sinal';
import { Telefones } from '../../telefones';
import {
  abrirViagem, ANDANDO, daVez, daVezDeQuem, distancia, esperaODestino, falaDaParada, falaDoComprovante, falaDoRegistro, falta, guardarRegistro, guardarTrajeto, metros, naMesmaCidade, PAROU, podeSeguir, proximo, receber,
  type NotaDaViagem, type ParadaDaViagem, type Posicao, type Registro, type Viagem,
} from '../../viagem';
import { cor, raio } from '../../tema';
import * as br from '../../formatos';
import { SeloDeTeste } from '../../de-teste';

const PARE = 'O caminhão está andando. Pare em local seguro para registrar.';
const DIRIGINDO = 'Não use o app dirigindo. Os botões voltam com o caminhão parado.';
// Muda a cada registro, também no canhoto, que não muda a situação: a placa volta, e a câmera fecha.
const passo = (v: Viagem) => `${v.situacao}-${daVez(v) ? proximo(daVez(v)!) : ''}`;
const ENCERRE_O_MDFE = 'A entrega terminou e o MDF-e ainda está aberto. Abra a Nota e toque em Descarreguei para encerrar.';
const ENCERRE_COM_OUTRA = 'Esta carga terminou, e há MDF-e aberto. Se ele também leva a outra carga, deixe aberto até ela terminar. Se não, abra a Nota e toque em Descarreguei.'; // #117
const SEM_LOCAL = 'O aparelho não informou a localização. Ligue o GPS e tente de novo. Sem ela o registro entra, mas a Empresa pode contestar.';

/** A Viagem (#100): o Caminhoneiro registra Cheguei e Liberado; a Empresa acompanha as Paradas. */
export default function TelaDaViagem() {
  const { f } = useLocalSearchParams<{ f?: string }>();
  const [v, setV] = useState<Viagem | null>();
  const [deOnde, setDeOnde] = useState<DeOnde>(); // perguntada só quando o app não leu a posição da saída
  const [recusado, setRecusado] = useState<{ id: string; motivo: string }>();
  const { erro, ocupado, agir } = useAcao();
  const [aqui, setAqui] = useState<Leitura>();
  const terminada = useRef<string>(undefined); // o Frete que terminou nesta tela: continua nela, para encerrar o MDF-e

  const ler = useCallback(async () => {
    const { erro: motivo, recusado: id } = await subir(); // o que ficou guardado vai antes: a tela já volta com ele
    setRecusado(id ? { id, motivo: motivo! } : undefined);
    const lida = await abrirViagem(f ?? terminada.current);
    setV(lida);
    await acertar(lida, !f).catch(() => {}); // a localização no trajeto (#103) nunca atrapalha a Viagem
  }, [f]);
  // Ao voltar da tela da Nota também relê: é lá que os documentos saem (#101).
  useFocusEffect(useCallback(() => {
    agir(ler);
    return aoVoltarOSinal(() => void agir(ler));
  }, [ler]));
  useEffect(() => {
    const espera = v?.nota?.situacao === 'Emitindo' ? 5000 : v?.so_dirijo && v.situacao === 'Carregado' && !v.nota?.autorizada ? 15000 : 0;
    if (!espera) return;
    const relogio = setTimeout(() => agir(ler), espera);
    return () => clearTimeout(relogio);
  }, [v]);

  const sair = () => agir(async () => {
    // De onde ele sai só serve à conta de quem cancela antes da estrada. Sem a localização, a tela pergunta a cidade uma vez, e ele sai do mesmo jeito.
    // Parado e com a tela já seguindo, o navegador não dá posição nova: vale a que ela tem, se for recente.
    const boa = (x?: Leitura) => !!x && !x.simulada && (x.accuracy ?? Infinity) <= SAIDA_VAGA;
    const l = !v!.carga || (boa(aqui) && recente(aqui!)) ? aqui : await lerPosicao().catch(() => undefined);
    const serve = !!v!.carga && boa(l);
    if (v!.carga && !serve && !deOnde) return setDeOnde({ municipio: '', uf: '' });
    setV(await receber(await chamar('rota.frete.viagem.sair', { viagem: v!.name, posicao: serve ? paraEnviar(l!) : undefined, ...(!serve && deOnde?.municipio && deOnde.uf ? deOnde : {}) })));
  });
  const seguir = () => agir(async () => {
    await guardarTrajeto(v!);
    await ler();
  });
  const montar = () => agir(async () => {
    await chamar('rota.frete.nota.montar', { viagem: v!.name });
    await ler();
  });
  const registrar: Acoes['registrar'] = async (foto, hora, posicao, quem) => {
    const parada = daVez(v!)!;
    if (proximo(parada) === 'Saída' && parada.ordem === v!.paradas.length) terminada.current = v!.frete;
    await guardarRegistro(v!, parada, foto, hora, posicao, quem);
    await ler();
  };
  const guardou = !!v && !recusado && (v.paradas.some((p) => [p.chegada, p.canhoto, p.saida].some((r) => r && !r.name)) || v.ocorrencias?.some((o) => !o.name));
  const andando = !!v?.dirijo && (aqui?.velocidade ?? 0) > ANDANDO;
  // Andando fica só a placa: o que tem campo se esconde sem sair da árvore, e o que foi digitado volta quando o caminhão parar.
  return (
    <Tela>
      {!andando && <Titulo>{v?.rota ?? 'Viagem'}</Titulo>}
      {!andando && <Aviso texto={erro} />}
      {!!recusado && !andando && <Recusado key={recusado.id} texto={`Um registro guardado foi recusado: ${recusado.motivo}`} botao="Apagar o registro recusado" ocupado={ocupado} apagar={() => agir(() => remover(recusado.id).then(ler))} />}
      {v === undefined && !erro && <Carregando oque="Buscando a sua Viagem"><OssoPlaca><OssoTrajeto botao={96} /></OssoPlaca><OssoPlaca><OssoDados n={3} /></OssoPlaca></Carregando>}
      {v === null && (
        <Vazio titulo="Você não tem Viagem marcada" texto="Quando fechar um Frete, as Paradas, os horários e os documentos aparecem aqui.">
          <BotaoLink href="/frete/mural" texto="Ver Cargas no Mural" icone="search" />
        </Vazio>
      )}
      {!!v && (
        <>
          {!andando && <Situacao viva situacao={v.situacao} texto={`${v.situacao}. ${v.dirijo ? (v.contratante_nome ? `Frete de ${v.contratante_nome}.` : 'Frete externo.') : `${v.contratado?.nome}, ${asPlacas(v.placas)}.${v.condutor ? ` Quem dirige: ${v.condutor}.` : ''}`}`} />}
          <SeloDeTeste teste={v.teste} viagem={{ chegou: v.paradas.some((p) => p.situacao !== 'Pendente') }} />
          {guardou && !andando && <Aviso tom="aviso" texto={REGISTRO_GUARDADO} />}
          {v.atribuo && <View style={andando && estilo.escondido}><Atribuir v={v} mudou={() => agir(ler)} /></View>}
          {v.dirijo && !!v.dividida?.aberta && <View style={andando && estilo.escondido}><CaminhaoDividido key={v.frete} frete={v.frete} depois={ler} /></View>}
          {v.dirijo ? <Placas key={passo(v)} v={v} aqui={aqui} setAqui={setAqui} andando={andando} ocupado={ocupado} sair={sair} deOnde={deOnde} setDeOnde={setDeOnde} seguir={seguir} montar={montar} registrar={registrar} ler={ler} /> : (
            <Duas>
              <Coluna>{v.paradas.map((p) => <DaEmpresa key={p.parada} v={v} p={p} ler={ler} />)}</Coluna>
              <Coluna estreita>
                {v.situacao === 'Interrompida' && <Aviso texto={PAROU} />}
                {v.situacao === 'Entregue' && !!v.nota?.mdfe_aberto && <Aviso tom="aviso" texto={ENCERRE_O_MDFE} />}
                {(!!v.nota || !!semNota(v) || !!v.repasse) && <Placa titulo="Documentos">
                  {v.nota ? <Texto>{`Nota: ${v.nota.situacao}. ${v.nota.autorizada ? 'Documentos autorizados.' : 'Aguardando os documentos.'}`}</Texto> : !!semNota(v) && <Texto apoio>{semNota(v)}</Texto>}
                  {!!v.nota?.vez && <Texto>{daVezDeQuem(v)}</Texto>}
                  {v.atribuo && v.situacao === 'Carregado' && !v.faltam.length && (!v.nota || v.nota.situacao === 'Cancelada') && (
                    <Botao e={botoes} texto={v.nota ? 'Montar outra Nota' : 'Montar a Nota'} ocupado={ocupado} acao={montar} />
                  )}
                  {v.nota?.notas ? <AsNotas notas={v.nota.notas} /> : !!v.nota?.nome && <BotaoLink secundario href={{ pathname: '/nota', params: { nome: v.nota.nome } }} texto="Abrir a Nota" icone="file-check" />}
                  <DoRepasse r={v.repasse} frete={v.frete} />
                </Placa>}
                <AberturasDoDacte v={v} />
                {!!v.dividida && <Placa titulo="Caminhão dividido"><DaDividida d={v.dividida} empresa={v.empresa !== false} /></Placa>}
                {v.empresa !== false && v.paradas.some((p) => p.tipo === 'Coleta' && p.saida) && !v.paradas.at(-1)!.chegada && <Placa titulo="Onde está o caminhão"><OndeEsta viagem={v.name} /></Placa>}
                {!!v.carga && <Telefones key={v.frete} frete={v.frete} />}
          <Outros v={v} />
              </Coluna>
            </Duas>
          )}
        </>
      )}
      {!v && !!erro && <Botao e={botoes} texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
    </Tela>
  );
}

const ANTES_DE_CARREGAR = ['A atribuir', 'Aguardando Motorista', 'Atribuída', 'A caminho da coleta', 'Na coleta'];
/** O que a Empresa lê enquanto não há Nota. Com duas coletas, a primeira já carregada conta como carregado. */
const semNota = (v: Viagem) =>
  v.situacao === 'Cancelada' ? '' : ANTES_DE_CARREGAR.includes(v.situacao) && !v.paradas.some((p) => p.tipo === 'Coleta' && p.saida) ? 'A Nota sai depois de o caminhão carregar.' : 'A Nota ainda não foi montada.';

/** As Notas da Viagem com várias coletas ou entregas (#115): cada uma se emite na tela dela. */
const AsNotas = ({ notas }: { notas: NotaDaViagem[] }) => (
  <>
    {notas.map((n, i) => (
      <View key={n.nome}>
        <Text role="status" style={e.texto}>{`Nota ${i + 1}, de ${n.entregas.join('; ')}: ${n.situacao}.${n.motivo ? ` ${n.motivo}` : ''}`}</Text>
        <LinkTexto href={{ pathname: '/nota', params: { nome: n.nome } }} texto={`Abrir a Nota ${i + 1}`} />
      </View>
    ))}
  </>
);

/** O que não é a ação de agora: uma linha para cada caminho. */
const Outros = ({ v }: { v: Viagem }) => {
  const doDono = v.atribuo && !v.empresa; // só do Caminhoneiro que tem o caminhão (#107)
  const cancela = !v.so_dirijo && !['Entregue', 'Cancelada'].includes(v.situacao);
  const ocorrencia = v.dirijo ? undefined : daOcorrencia(v);
  if (!doDono && !cancela && !v.dirijo && !ocorrencia) return null;
  return (
    <Placa titulo="Mais desta Viagem">
      <Lista>
        {!!ocorrencia && <LinhaLink icone="triangle-alert" titulo={ocorrencia} href={{ pathname: '/frete/ocorrencia', params: { f: v.frete } }} />}
        {doDono && <LinhaLink icone="receipt" titulo="Despesas desta Viagem" href={{ pathname: '/frete/despesas', params: { v: v.name, f: v.frete } }} />}
        {doDono && !v.carga && <LinhaLink icone="file-pen" titulo="CIOT e dados do Frete externo" href={{ pathname: '/frete/externo', params: { f: v.frete } }} />}
        {v.dirijo && <LinhaLink icone="map-pin" titulo="Localização no trajeto" href="/frete/localizacao" />}
        {cancela && <LinhaLink icone="ban" titulo="Cancelar o Frete" href={{ pathname: '/frete/cancelar', params: { f: v.frete } }} />}
      </Lista>
    </Placa>
  );
};

/** Todas as Paradas na ordem, com a de agora marcada. */
const Percurso = ({ v }: { v: Viagem }) => {
  const agora = daVez(v);
  const passos = v.paradas.map((p): Passo => ({
    titulo: `${p.municipio}/${p.uf}`,
    sub: `${p === agora ? 'Agora. ' : ''}${p.tipo}. ${p.situacao === 'Pendente' ? `Até ${quando(p.janela_fim)}` : p.saida ? `${p.situacao}, saída em ${quando(p.saida.hora)}` : p.chegada ? `Chegou em ${quando(p.chegada.hora)}` : p.situacao}.`,
    estado: p === agora ? 'agora' : p.saida || p.situacao.startsWith('Concluída') || p.situacao === 'Recusada' ? 'feito' : 'depois',
  }));
  const fuso = avisoDoFuso(v.paradas.map((p) => p.uf));
  return (
    <Placa titulo="Paradas">
      {!!fuso && <Texto apoio>{fuso}</Texto>}
      <LinhaDoTempo passos={passos} />
    </Placa>
  );
};

/** O que a estrada precisa, em linhas curtas, embaixo do lugar em letra grande (docs/telas.md: até 3 linhas e 120 caracteres por texto). */
const naEstrada = (p: ParadaDaViagem, longe?: number) => {
  const chegou = p.situacao === 'Chegou' && hora(p.chegada!.hora);
  if (chegou) return [`${p.tipo}. Chegada ${chegou.length === 5 ? 'às' : 'em'} ${chegou}.`];
  if (p.situacao !== 'Pendente') return [`${p.tipo}. ${p.situacao}.`];
  return [`${p.tipo} até ${hora(p.janela_fim)}.`, ...(longe === undefined ? [] : [longe < 100 ? 'Você está no local.' : `Faltam ${distancia(longe)} em linha reta.`])];
};
/** Só a hora quando é hoje; noutro dia, com a data. */
const hora = (texto: string) => {
  const d = new Date();
  const hoje = [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
  return texto.startsWith(hoje) ? texto.slice(11, 16) : quando(texto);
};

/** O Ouvir cala quando o texto muda, e na estrada a distância muda a toda hora: enquanto a voz fala, o texto dela espera. */
function OuvirSemCalar({ texto }: { texto: string }) {
  const [dito, setDito] = useState(texto);
  useEffect(() => {
    if (dito === texto) return;
    let relogio: ReturnType<typeof setTimeout> | undefined;
    let vivo = true;
    const trocar = async () => {
      const falando = await isSpeakingAsync().catch(() => false);
      if (!vivo) return;
      if (falando) relogio = setTimeout(trocar, 1000);
      else setDito(texto);
    };
    void trocar();
    return () => {
      vivo = false;
      clearTimeout(relogio);
    };
  }, [dito, texto]);
  return <Ouvir texto={dito} />;
}

const SAIDA_VAGA = 5000; // metros de erro, como no servidor (viagem.py)
type DeOnde = { municipio: string; uf: string };
type Acoes = { v: Viagem; ocupado: boolean; sair: () => void; deOnde?: DeOnde; setDeOnde: (d: DeOnde) => void; seguir: () => void; montar: () => void; registrar: (foto: string, hora: Marca, posicao: Posicao | null, quem?: Quem) => Promise<void>; ler: () => Promise<unknown> };

/** Uma Parada por placa, a da vez primeiro. Com o caminhão andando fica só ela, sem nada para tocar além do Ouvir. */
function Placas({ v, aqui, setAqui, andando, ocupado, sair, deOnde, setDeOnde, seguir, montar, registrar, ler }: Acoes & { aqui?: Leitura; setAqui: (l: Leitura) => void; andando: boolean }) {
  const [i, setI] = useState(0);
  const [fotografando, setFotografando] = useState(false);
  const toque = useRef(0);
  useEffect(() => {
    // Com a câmera aberta para de seguir: parado, o navegador só dá posição nova a um pedido novo, e o da foto esperaria à toa.
    if (fotografando) return;
    let parar: (() => void) | undefined;
    let vivo = true;
    acompanhar((l) => vivo && setAqui(l)).then((p) => (vivo ? (parar = p) : p()), () => {});
    return () => {
      vivo = false;
      parar?.();
    };
  }, [fotografando]);

  const atual = daVez(v);
  const paradas = atual ? [atual, ...v.paradas.filter((p) => p !== atual)] : v.paradas;
  const n = andando ? 0 : i;
  const p = paradas[n];
  const ponto = p.latitude && p.longitude ? { latitude: p.latitude, longitude: p.longitude } : undefined;
  const longe = aqui && ponto && metros(aqui, ponto);
  const lugar = `${p.municipio}/${p.uf}`;
  const titulo = andando ? lugar : `${p.tipo} em ${lugar}`;
  const linhas = andando ? naEstrada(p, longe) : [falaDaParada(v, p, longe).slice(titulo.length + 1).trim()];
  const parada = v.situacao === 'Interrompida';
  const aviso = p !== atual ? undefined : parada ? PAROU : falta(v, p);
  const naParada = p === atual && p.situacao === 'Chegou' ? p : undefined; // a Ocorrência nasce na Parada em que ele está
  const ir = (passo: number) => !andando && setI((x) => Math.min(Math.max(x + passo, 0), paradas.length - 1));

  if (fotografando && atual && !andando) return <Registrar p={atual} registrar={registrar} cancelar={() => setFotografando(false)} />;
  const placa = (
    <View
      role="article"
      aria-label={`Placa ${n + 1} de ${paradas.length}`}
      onTouchStart={(ev) => (toque.current = ev.nativeEvent.pageX)}
      onTouchEnd={(ev) => {
        const andou = ev.nativeEvent.pageX - toque.current;
        if (Math.abs(andou) > 80) ir(andou < 0 ? 1 : -1);
      }}
    >
      <Placa viva={andando}>
        <View style={andando ? { gap: 18 } : e.comOuvir}>
          <View style={andando ? { gap: 6 } : e.encolhe}>
            <Text role="heading" aria-level={2} style={andando ? [e.valor, e.sobreMarca] : e.tituloPlaca}>{titulo}</Text>
            {linhas.map((linha, i) => <Text key={i} style={[e.texto, andando && e.sobreMarca]}>{linha}</Text>)}
          </View>
          <OuvirSemCalar key={p.parada} texto={`${[`${titulo}.`, ...linhas, !andando && aviso].filter(Boolean).join(' ')} Placa ${n + 1} de ${paradas.length}.`} />
        </View>
        {andando && <Aviso tom="aviso" texto={DIRIGINDO} />}
        {!andando && (
          <>
            <Aviso tom={parada ? 'erro' : 'aviso'} texto={aviso || ''} />
            {p === atual && !parada && (!v.carga || !v.faltam.includes('CIOT')) && (
              <>
                {v.situacao === 'Atribuída' && !!v.carga && <Texto apoio>Ao sair, o app guarda de onde o caminhão partiu. Se o Frete cair antes da estrada, é disso que saem os km da ida e da volta. A Empresa vê os km, não o lugar. Sem a localização, você sai do mesmo jeito.</Texto>}
                {v.situacao === 'Atribuída' && !!deOnde && (
                  <>
                    <Aviso tom="aviso" texto="O app não leu a sua localização. Diga de que cidade você está saindo; a Empresa vê essa cidade. Se não quiser dizer, toque em Sair para a coleta de novo: aí vocês combinam os km." />
                    <CampoCidade e={botoes} rotulo="Cidade de onde você está saindo" valor={deOnde.municipio} uf={deOnde.uf} mudar={(municipio, uf) => setDeOnde({ municipio, uf })} />
                  </>
                )}
                {v.situacao === 'Atribuída' && <Segurar texto="Sair para a coleta" ajuda="Segure por 1 segundo para sair" ocupado={ocupado} acao={sair} />}
                {podeSeguir(v) && <Segurar texto="Iniciar trajeto" ajuda="Segure por 1 segundo para iniciar" ocupado={ocupado} acao={seguir} />}
                {(v.situacao !== 'Carregado' || naMesmaCidade(v)) && !(proximo(p) === 'Saída' && esperaODestino(p)) && <Segurar texto={{ Chegada: 'Cheguei', Canhoto: 'Comprovar a entrega', 'Saída': 'Liberado' }[proximo(p)]} ajuda="Segure por 1 segundo para tirar a foto" ocupado={ocupado} acao={() => setFotografando(true)} />}
                {v.situacao === 'Carregado' && !naMesmaCidade(v) && !v.faltam.length && (!v.nota || v.nota.situacao === 'Cancelada') && (
                  <Botao e={botoes} texto={v.nota ? 'Montar outra Nota' : 'Montar a Nota'} ocupado={ocupado} acao={montar} />
                )}
              </>
            )}
            {v.situacao === 'Entregue' && !!v.nota?.mdfe_aberto && <Aviso tom="aviso" texto={v.dividida?.mais_uma ? ENCERRE_COM_OUTRA : ENCERRE_O_MDFE} />}
            {v.nota?.notas ? <AsNotas notas={v.nota.notas} /> : !!v.nota?.nome && (
              <>
                <Text role="status" style={e.texto}>{`Nota: ${v.nota.situacao}.${v.nota.motivo ? ` ${v.nota.motivo}` : ''}`}</Text>
                {/* Principal só quando é a Nota que segura o caminhão: antes de sair carregado e para encerrar o MDF-e. */}
                <BotaoLink secundario={!((v.situacao === 'Carregado' && !v.nota.autorizada) || (v.situacao === 'Entregue' && v.nota.mdfe_aberto))} href={{ pathname: '/nota', params: { nome: v.nota.nome } }} texto="Abrir a Nota" icone="file-check" />
              </>
            )}
            {p === atual && <ConviteDoRecebedor v={v} p={p} depois={ler} />}
            {!!v.so_dirijo && !!v.nota?.dacte && v.situacao !== 'Entregue' && <MostrarNaFiscalizacao v={v} />}
            {!!daOcorrencia(v) && <LinkTexto href={{ pathname: '/frete/ocorrencia', params: { f: v.frete, ...(naParada && { p: naParada.parada }) } }} texto={daOcorrencia(v, naParada)!} />}
            <View style={estilo.junto}>
              <Text style={e.apoio}>{`${p.endereco}. CEP ${br.cep(p.cep)}.`}</Text>
              {!!ponto && <NoMapa ponto={ponto} rotulo={`Abrir no mapa o local da ${p.tipo.toLowerCase()}`} />}
              <Registros p={p} />
              <CapacidadeDaParada viagem={v.name} p={p} depois={ler} />
              <EstadiaDaParada p={p} depois={ler} />
            </View>
            <View style={e.entre}>
              <Seta texto="‹" rotulo="Placa anterior" parada={n === 0} acao={() => ir(-1)} />
              <Text style={e.forte}>{`${n + 1} de ${paradas.length}`}</Text>
              <Seta texto="›" rotulo="Próxima placa" parada={n === paradas.length - 1} acao={() => ir(1)} />
            </View>
          </>
        )}
      </Placa>
    </View>
  );
  // A placa fica no mesmo lugar da árvore andando ou parado: o Ouvir não pode calar no meio.
  return (
    <Duas>
      <Coluna>{placa}</Coluna>
      {!andando && (
        <Coluna estreita>
          <ALocalizacaoMudou />
          <Percurso v={v} />
          <AberturasDoDacte v={v} />
          {(v.dividida?.mais_uma || v.dividida?.outro) && <Placa titulo="Caminhão dividido"><DaDividida d={v.dividida} empresa={false} /></Placa>}
          {!!v.carga && <Telefones key={v.frete} frete={v.frete} />}
          <Outros v={v} />
        </Coluna>
      )}
    </Duas>
  );
}

/** A foto ao vivo; a hora é a da foto, e a posição é lida na mesma hora. */
function Registrar({ p, registrar, cancelar }: { p: ParadaDaViagem; registrar: Acoes['registrar']; cancelar: () => void }) {
  const canhoto = proximo(p) === 'Canhoto';
  const [quem, setQuem] = useState<Quem>();
  const [semLocal, setSemLocal] = useState<{ foto: string; hora: Marca }>();
  const { erro, ocupado, agir } = useAcao();
  const comLocal = async (foto: string, hora: Marca) => {
    const l = await lerPosicao().catch(() => undefined);
    if (!l) return setSemLocal({ foto, hora });
    if ((l.velocidade ?? 0) > ANDANDO) throw new Error(PARE);
    await registrar(foto, hora, paraEnviar(l), quem);
  };
  if (semLocal)
    return (
      <Placa>
        <Aviso texto={SEM_LOCAL} />
        <Aviso texto={erro} />
        <Botao e={botoes} texto="Tentar a localização de novo" ocupado={ocupado} acao={() => agir(() => comLocal(semLocal.foto, semLocal.hora))} />
        <Botao e={botoes} secundario texto="Registrar sem a localização" ocupado={ocupado} acao={() => agir(() => registrar(semLocal.foto, semLocal.hora, null, quem))} />
      </Placa>
    );
  if (canhoto && !quem) return <Placa titulo="Quem recebeu a carga?"><QuemRecebeu depois={setQuem} cancelar={cancelar} /></Placa>;
  const oque = proximo(p) === 'Chegada' ? `a chegada na ${p.tipo.toLowerCase()}` : `a saída da ${p.tipo.toLowerCase()}`;
  return (
    <Placa titulo={canhoto ? 'Foto do canhoto assinado' : proximo(p) === 'Chegada' ? 'Foto da chegada' : 'Foto da saída'}>
      <Foto pedido={canhoto ? 'Fotografe o canhoto assinado, inteiro e de perto, com o nome e a assinatura para ler.' : `Tire a foto que mostra ${oque}: o portão, a doca ou a placa do local.`} aoTirar={(foto) => comLocal(foto, marca())} cancelar={cancelar} />
    </Placa>
  );
}

/** Abrir ou acompanhar uma Ocorrência (#109). Na entrega sem quem assine, é o caminho. */
const daOcorrencia = (v: Viagem, p?: ParadaDaViagem) => {
  if (['A atribuir', 'Atribuída', 'Cancelada'].includes(v.situacao)) return undefined;
  const abertas = v.ocorrencias?.length ?? 0;
  return p && proximo(p) === 'Canhoto' ? 'Ninguém assina? Abra uma Ocorrência' : abertas ? `Ocorrências abertas: ${abertas}` : 'Aconteceu algo? Abra uma Ocorrência';
};

const Registros = ({ p }: { p: ParadaDaViagem }) => (
  <>
    {p.chegada && <DoRegistro nome="Chegada" r={p.chegada} parada={p} />}
    {p.canhoto && <DoRegistro nome="Canhoto" r={p.canhoto} parada={p} />}
    {p.confirmacao && <Text style={e.apoio}>{`Confirmada no app em ${quando(p.confirmacao.hora)}. ${falaDoComprovante(p.confirmacao)}`}</Text>}
    {p.saida && <DoRegistro nome="Saída" r={p.saida} parada={p} />}
  </>
);

function DoRegistro({ nome, r, parada }: { nome: string; r: Registro; parada: ParadaDaViagem }) {
  const { erro, ocupado, agir } = useAcao();
  const rotulo = nome === 'Canhoto' ? 'Ver a foto do canhoto' : `Ver a foto da ${nome.toLowerCase()} na ${parada.tipo.toLowerCase()}`;
  return (
    <View>
      <Text style={e.apoio}>{`${nome}: ${falaDoRegistro(r)}${r.recebedor_nome ? ` ${falaDoComprovante(r)}` : ''}`}</Text>
      {!!r.name && (
        <Pressable role="link" aria-label={rotulo} disabled={ocupado} onPress={() => agir(() => abrir(`/api/method/rota.frete.viagem.foto?registro=${r.name}`, `${r.name}.jpg`, 'image/jpeg'))}>
          <Text style={e.linkTexto}>{rotulo}</Text>
        </Pressable>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

const DaEmpresa = ({ v, p, ler }: { v: Viagem; p: ParadaDaViagem; ler: Acoes['ler'] }) => (
  <View role="article" aria-label={`Parada ${p.ordem}`}>
    <Placa>
      <Situacao situacao={p.situacao} texto={`${p.ordem}. ${p.tipo} em ${p.municipio}/${p.uf}: ${p.situacao}`} />
      <View style={estilo.junto}>
        <Previsao p={p} />
        {!!p.recusa && (p.situacao === 'Chegou' || !!p.recusa.falta) && <LinkTexto href={{ pathname: '/frete/ocorrencia', params: { f: v.frete } }} texto={p.recusa.situacao === 'Com destino' ? 'Carga recusada: ver o destino' : 'Carga recusada: escolher o destino'} />}
        <Registros p={p} />
        <CapacidadeDaParada viagem={v.name} p={p} depois={ler} />
        <EstadiaDaParada p={p} depois={ler} />
        <ConviteDoRecebedor v={v} p={p} depois={ler} />
      </View>
    </Placa>
  </View>
);

/** Quem aceitou uma explicação que mudou (#108) fica sabendo aqui que o trajeto não está sendo compartilhado. */
function ALocalizacaoMudou() {
  const [mudou, setMudou] = useState(false);
  useFocusEffect(useCallback(() => void mudouOTexto().then(setMudou, () => {}), []));
  return <Aviso tom="aviso" texto={mudou ? 'A explicação da localização mudou. Nada é compartilhado até você aceitar de novo.' : ''} />;
}

// Em Text, e não em Icone: no aparelho o Icone ainda não desenha nada, e a seta não tem palavra ao lado.
const Seta = ({ texto, rotulo, parada, acao }: { texto: string; rotulo: string; parada: boolean; acao: () => void }) => (
  <Pressable role="button" aria-label={rotulo} aria-disabled={parada} disabled={parada} onPress={acao} style={[estilo.seta, parada && { opacity: 0.4 }]}>
    <Text style={estilo.sinal}>{texto}</Text>
  </Pressable>
);

const estilo = StyleSheet.create({
  seta: { width: 56, height: 56, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.controle, alignItems: 'center', justifyContent: 'center' },
  junto: { gap: 12 },
  escondido: { display: 'none' },
  sinal: { fontSize: 36, lineHeight: 44, color: cor.tinta },
});
