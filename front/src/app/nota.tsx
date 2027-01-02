// Criar nota (#55): um formulário só, Conferir, Emitir assinado pelo aparelho (#63), a situação até a resposta
// da SEFAZ e o DACTE e o DAMDFE. A API é rota.emissor.emissao (salvar, ler, emitir, baixar). A tela só compõe as
// partes, que ficam em src/nota/.
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState, type ComponentRef } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { Chegou } from '../carregando';
import { Botao } from '../componentes';
import { abrirNota } from '../guardadas';
import { PassoDaUFBloco } from '../liberacao';
import { ArquivosDaNota } from '../nota/arquivos';
import { CiotDaNota } from '../nota/ciot';
import { eCorrecao, estadoDa, Faixa, lerNota, Placa, useEstilos, type Nota } from '../nota/comum';
import { passosDa } from '../nota/documentos';
import { ComecarPelaDanfe, chamadaDaFase, falaDaLeitura, type Fase } from '../nota/comecar';
import { BarraDeEmitir, Conferir, ConferirEstadia, falaDoConferir, useAntt } from '../nota/conferir';
import { ConferirCorrecao } from '../nota/correcao';
import { Averbacao, useNota } from '../nota/emissao';
import { useAcoesDepoisDeEmitir } from '../nota/eventos';
import { faltaCadastro, FaltaSoIsto, temOQuePerguntar } from '../nota/falta';
import { EditarNota, useFormulario } from '../nota/formulario';
import { MdfeAberto, useFrota } from '../nota/frota';
import { MdfeNaNff } from '../nota/nff';
import { docsComQr, QrDaNota } from '../nota/qr-da-nota';
import { useLeituraGuardada } from '../nota/leitura-guardada';
import { useDigitado, useNotaNova, useSalvar } from '../nota/salvar';
import { chamadaDoConferir, NotaCarregando } from '../nota/carregando';
import { chamadaDa, DadosDaNota, falaDa, PodeSair, Situacao } from '../nota/situacao';
import { MdfeDaTransportadora } from '../nota/subcontratacao';
import { useMarca } from '../marca';
import { cadastroMudou, faltaNoCadastro, lerProntidao } from '../para-emitir';
import { Aviso, BotaoLink, botoes, Chamada, Coluna, Duas, LinhaDoTempo, LinkTexto, mdfeSaiu, SeloDaNota, Tela, Texto, useLargo, Voltar } from '../pecas';
import { ProcuracaoNFSe } from '../procuracao';
import { listar } from '../rascunho-guardado';
import { sessaoAcabou, useSemSinal } from '../sinal';

// O que foi no CIOT declarado pelo app também não muda (#89 c).
const soOMdfeMuda = (nota?: Nota) => {
  const saiu = nota && mdfeSaiu(nota);
  const muda = [saiu ? '' : 'caminhão, motorista', 'percurso', nota?.ciot_gerado ? '' : `NCM, CIOT, ${saiu ? 'vencimento das parcelas' : 'pagamento'}`, 'seguro, averbação e vale-pedágio'];
  return `O CT-e já foi autorizado e não muda. Aqui você corrige o que vai no MDF-e: ${muda.filter(Boolean).join(', ')}.`;
};

export default function CriarNota() {
  const { cores, e } = useEstilos();
  const { nome, preparar, rascunho, mao } = useLocalSearchParams<{ nome?: string; preparar?: string; rascunho?: string; mao?: string }>();
  const f = useFormulario();
  const { nota, erro, agir, emitir, saiu, abrir } = useNota(nome, f.aplicar);
  const frota = useFrota(nome, f, agir, nota);
  const { guardadoAs, salvar } = useSalvar(rascunho, { ...f.estado, reboques: frota.reboques });
  const semSinal = useSemSinal();
  const largo = useLargo();
  // A Nota nova começa pela DANFE; a que já existe abre no Conferir, e a preparada para o TAC, no formulário.
  const [fase, setFase] = useState<Fase>(nome || preparar || rascunho || mao ? 'formulario' : 'danfe');
  useLeituraGuardada(f, nota, () => setFase((atual) => (atual === 'ruim' ? 'lida' : atual))); // quem já está no formulário fica nele
  const acoes = useAcoesDepoisDeEmitir(nota, agir); // as placas "Já descarregou?" e "Algo errado?"
  const [noPasso, setConferindo] = useState<boolean>();
  const [corrigindo, setCorrigindo] = useState(false); // recusada: o formulário só abre no toque
  // O formulário abre no topo, no primeiro campo que falta ('erro'), num campo pelo rótulo ou só com as perguntas do que falta ('falta').
  const [abre, setAbre] = useState('topo');
  const { situacao, editavel, esperando, naoSaiu } = estadoDa(nota);
  const abrindo = Boolean(nome) && !nota; // sem ela na tela, Conferir criaria outra Nota, e a carga apagaria o digitado (#101)
  const paraTac = Boolean(preparar || nota?.tac_documento); // quem emite é o TAC, em /preparada (#88)
  // A Nota já guardada abre no Conferir, com o que falta em cima. O Preencher o que falta pergunta só isso; o lápis leva
  // ao formulário, no campo daquela linha.
  const comOTac = paraTac && ['Enviada', 'Aceita'].includes(nota?.preparo ?? ''); // corrigir, emitir de novo e devolver também são lá
  const conferindo = !nota?.so_estadia && (noPasso ?? (Boolean(nome) && !paraTac && (situacao === 'Rascunho' || situacao === 'Pronta para emitir')));
  // Recusada pela SEFAZ, a pessoa vê primeiro o que houve e o que fazer; o formulário vem depois.
  const terminouNoCte = Boolean(nota?.mdfe_dela); // o MDF-e é o da transportadora: não há mais o que emitir
  const recusa = situacao === 'Rejeitada' || (situacao === 'Só CT-e autorizado' && !terminouNoCte);
  // Voltou da SEFAZ sem sair inteira: a tela larga o Conferir e a correção e diz o que falta, em vez de repetir o Emitir.
  useEffect(() => {
    if (!recusa && !terminouNoCte) return;
    setConferindo(undefined);
    setCorrigindo(false);
    setAbre('topo');
  }, [situacao]);
  // Enviada, a Nota mostra a situação e as ações de um lado e os dados e os arquivos do outro.
  const enviada = Boolean(nota?.name && situacao && situacao !== 'Rascunho' && situacao !== 'Pronta para emitir');

  // O rascunho deste aparelho, aberto pelo id: o formulário espera ele chegar, para não salvar vazio por cima.
  const [reaberto, setReaberto] = useState<'sim' | 'sumiu' | undefined>(rascunho ? undefined : 'sim');
  useEffect(() => {
    if (!rascunho) return;
    listar().catch(() => []).then((guardados) => {
      const achado = guardados.find((r) => r.id === rascunho);
      if (achado) {
        f.reabrir(achado);
        frota.setReboques((achado.formulario?.reboques as string[] | undefined) ?? []);
      }
      setReaberto(achado ? 'sim' : 'sumiu');
    });
  }, [rascunho]);

  useDigitado(nome, editavel ? nota : undefined, f.estado, frota.reboques, (achado) => {
    f.reabrir(achado);
    frota.setReboques((achado.formulario?.reboques as string[] | undefined) ?? []);
    editar(!paraTac && nota && perguntar(nota) ? 'falta' : 'topo');
  });

  const parada = useNotaNova(preparar ? 'nova-para-o-tac' : 'nova', !nome && !rascunho && !nota && !guardadoAs, f.estado, frota.reboques);
  const [lendo, setLendo] = useState(false); // com a DANFE escolhida, continuar a outra faria a leitura entrar por cima
  const continuarParada = () => {
    f.reabrir(parada!);
    frota.setReboques((parada!.formulario?.reboques as string[] | undefined) ?? []);
    setFase('formulario');
  };

  // Guardado sem sinal, a confirmação fica no topo e a tela sobe até ela: o Conferir fica no fim de um formulário longo.
  const confirmacao = useRef<ComponentRef<typeof View>>(null);
  useEffect(() => {
    // shortcut: scrollIntoView só existe no web (react-native-web); no aparelho o aviso fica no topo sem rolar, até a
    // Tela (pecas.tsx) dar acesso ao ScrollView para um scrollTo.
    if (guardadoAs) (confirmacao.current as unknown as { scrollIntoView?: () => void } | null)?.scrollIntoView?.();
  }, [guardadoAs]);

  const editar = (onde = 'topo') => (f.marcar(nota), setAbre(onde), setConferindo(false), setCorrigindo(true));
  // Sem o cadastro o servidor não lê a foto nem guarda a Nota nova: a pessoa completa só o que falta e volta para esta
  // tela, que segue do ponto em que parou, com a DANFE e o que foi digitado. Sem sinal, ou se a sessão acabou, não dá para
  // perguntar: segue, e o rascunho fica no aparelho.
  const parado = useRef<() => unknown>(undefined);
  const comCadastro = async (seguir: () => unknown, semOCaminhao = false) => {
    const falta = nota || preparar ? undefined : faltaNoCadastro((await Promise.race([lerProntidao().catch(() => undefined), sessaoAcabou()])) ?? undefined);
    if (!falta || (semOCaminhao && falta.ver)) return seguir();
    parado.current = seguir;
    router.push({ pathname: '/documentos', params: { ...falta, volta: '1' } });
  };
  useFocusEffect(
    useCallback(() => {
      const seguir = parado.current;
      parado.current = undefined;
      // Voltou sem fazer o cadastro: fica onde estava. Só sem o caminhão, a Nota é guardada e o Conferir diz o que falta.
      if (seguir) lerProntidao().then((posso) => (posso.caminho || posso.da_empresa ? seguir() : setLendo(false)), () => setLendo(false));
    }, []),
  );
  const conferir = () => comCadastro(() =>
    agir(() =>
      salvar(f.corpo(nota, frota.doCorpo), nota, () => {
        f.setFoto(undefined); // apagada pelo servidor junto com o salvar
        void f.soltarLinhas(); // confirmou: as linhas da foto lida sem sinal saem do aparelho (#99)
        setConferindo(true);
      }, f.linhas),
    ),
  );

  // O que falta é do cadastro: vai a Documentos e, na volta, a Nota se confere de novo com o que entrou lá.
  const completarCadastro = async () => {
    const falta = faltaNoCadastro(await lerProntidao().catch(() => undefined));
    parado.current = conferir;
    router.push({ pathname: '/documentos', params: { ...falta, volta: '1' } });
  };

  // O aviso da inscrição do emitente: corrige no cadastro e, na volta, a Nota se confere de novo.
  const corrigirEmitente = () => {
    parado.current = conferir;
    router.push(nota?.empresa ? '/empresa?ver=dados' : { pathname: '/documentos', params: { volta: 'corrigir' } });
  };

  const corrigirRntrc = () => {
    parado.current = conferir;
    router.push(nota?.empresa ? '/empresa?ver=dados' : { pathname: '/documentos', params: { ver: 'rntrc', volta: 'corrigir' } });
  };

  const umCteSo = (sim: boolean) => void agir(() => salvar({ ...f.corpo(nota, frota.doCorpo), simplificado: sim ? 1 : 0 }, nota, () => undefined));

  // Depois do 203, a pessoa pede o credenciamento e confirma; a Nota segue a mesma, pronta para emitir de novo (#83).
  const confirmarLiberacao = () =>
    agir(async () => {
      await chamar('rota.emissor.liberacao.confirmar', { nota: nome });
      cadastroMudou(); // o menu do lado tira o Falta
      return lerNota(nome ?? '');
    });

  // Um rascunho novo com os dados que se repetem; o servidor deixa de fora o que é só desta viagem.
  const outraIgual = () =>
    agir(async () => {
      router.push({ pathname: '/nota', params: { nome: await chamar('rota.emissor.emissao.copiar', { nota: nota!.name }) } });
    });

  // Lida a DANFE, a Nota é guardada e o servidor diz o que falta: a tela pergunta só isso, ou vai direto ao Conferir.
  // O formulário inteiro só abre se ela pedir: em Ver tudo, no lápis ou em Preencher à mão.
  const [travou, setTravou] = useState(false); // o servidor recusou guardar: a tela oferece o formulário
  // As várias entregas de um Frete (#115) só se completam no formulário inteiro.
  const perguntar = (de: Nota) => !f.doFrete.length && temOQuePerguntar(de, frota.temFrota);
  const continuar = () => comCadastro(() => {
    return agir(async () => {
      try {
        const salva = await salvar(f.corpo(nota, frota.doCorpo), nota, () => (f.setFoto(undefined), void f.soltarLinhas()), f.linhas);
        if (salva) {
          const pergunta = perguntar(salva);
          f.marcar(salva);
          setAbre(pergunta ? 'falta' : 'topo');
          setConferindo(!pergunta);
          setFase('formulario');
        }
        return salva;
      } catch (x) {
        setTravou(true);
        throw x;
      }
    });
  });

  // Conferindo, a tela vira "Confira a sua Nota" e usa a largura toda no computador (resumo e o que vai sair).
  const aberta = !abrindo && !nota?.so_estadia && !frota.abertas.length && frota.conferido && !(situacao && !editavel);
  const noConferir = aberta && conferindo;
  const antt = useAntt(nota, noConferir && !paraTac);
  const podeEditar = aberta && reaberto === 'sim';
  const fechado = (recusa || terminouNoCte) && podeEditar && !conferindo && !corrigindo; // antes de corrigir, só o que houve e o que fazer
  const soFalta = Boolean(nota && podeEditar && !conferindo && abre === 'falta');
  // Cada passo abre no topo: sem isto, a tela nova herda a rolagem da anterior. O primeiro campo que falta rola sozinho.
  // 'nearest': quem já está no topo não anda.
  const topo = useRef<ComponentRef<typeof View>>(null);
  const passo = noConferir ? 'conferir' : soFalta ? 'falta' : fase;
  useEffect(() => {
    if (passo !== 'formulario' || abre === 'topo') (topo.current as unknown as HTMLElement | null)?.scrollIntoView?.({ block: 'nearest' });
  }, [passo]);
  // Emitiu, encerrou ou foi recusada: o que mudou está no título, e a tela sobe até ele.
  const antes = useRef(situacao);
  useEffect(() => {
    if (antes.current && situacao !== antes.current) (topo.current as unknown as { scrollIntoView?: () => void } | null)?.scrollIntoView?.();
    antes.current = situacao;
  }, [situacao]);
  const soMdfe = situacao === 'Só CT-e autorizado' && podeEditar && !fechado && !paraTac && !nota?.so_estadia && <Faixa tom="aviso" texto={soOMdfeMuda(nota)} />;
  const SoDocumento = nota && eCorrecao(nota) ? ConferirCorrecao : ConferirEstadia;
  const formulario = abrindo ? (
    <Botao e={botoes} texto="Tentar de novo" acao={() => agir(() => abrirNota(nome!))} /> // sem o erro, a tela é a NotaCarregando
  ) : nota?.so_estadia ? (
    editavel ? <SoDocumento nota={nota} emitir={emitir} /> : null
  ) : frota.abertas.length ? (
    <MdfeAberto frota={frota} f={f} />
  ) : !podeEditar || fechado ? null : fase !== 'formulario' ? (
    <ComecarPelaDanfe f={f} agir={agir} fase={fase} setFase={setFase} continuar={continuar} podeLer={() => new Promise<void>((pode) => void comCadastro(pode, true))} travou={travou} aoLer={setLendo} />
  ) : soFalta ? (
    <FaltaSoIsto f={f} nota={nota!} frota={frota} agir={agir} conferir={conferir} verTudo={() => editar('topo')} naBarra={!largo} />
  ) : !conferindo ? (
    <EditarNota f={f} nota={nota} frota={frota} agir={agir} paraTac={paraTac} conferir={conferir} conferirSecundario={esperando} irA={abre} />
  ) : (
    <Conferir f={f} nota={nota} antt={antt} corrigirRntrc={corrigirRntrc} paraTac={paraTac} emitir={emitir} corrigir={editar} preencher={paraTac || f.doFrete.length ? () => editar('erro') : nota && perguntar(nota) ? () => editar('falta') : undefined}
      completarCadastro={!paraTac && nota && !nota.empresa && faltaCadastro(nota) ? completarCadastro : undefined} corrigirEmitente={corrigirEmitente} umCteSo={umCteSo} />
  );

  const passoAPasso = useRef<ComponentRef<typeof View>>(null);
  const passos = nota?.passo_a_passo_uf || nota?.passo_a_passo_procuracao ? (
    <View ref={passoAPasso}>
      {nota?.passo_a_passo_uf ? (
        <Placa titulo="Liberação do CNPJ no seu estado">
          <PassoDaUFBloco dados={nota.passo_a_passo_uf} aoConfirmar={confirmarLiberacao} />
        </Placa>
      ) : null}
      {nota?.passo_a_passo_procuracao ? (
        <Placa titulo={nota.passo_a_passo_procuracao.pela_cnta ? 'NFS-e pela CNTA' : 'NFS-e por procuração'}>
          <ProcuracaoNFSe dados={nota.passo_a_passo_procuracao} texto={e.texto} secao={e.rotulo} cor={cores.verde} />
        </Placa>
      ) : null}
    </View>
  ) : null;
  const resolve = nota?.o_que_resolve;
  const irAoPasso = () => (passoAPasso.current as unknown as { scrollIntoView?: () => void } | null)?.scrollIntoView?.();
  // Recusa que nenhum dado da Nota resolve: o principal leva ao que resolve, e Corrigir os dados vem depois.
  const principal = !resolve ? null
    : resolve.tipo === 'viagem' ? <BotaoLink href={{ pathname: '/nota', params: { nome: resolve.nota } }} texto="Abrir a viagem aberta" push />
    : resolve.tipo === 'emitente' ? <BotaoLink href={nota?.empresa ? '/empresa?ver=dados' : '/documentos'} texto={nota?.empresa ? 'Ver os dados da Empresa' : 'Ver os seus documentos'} push />
    : resolve.tipo === 'suporte' ? <BotaoLink href="/chamados" texto="Falar com o suporte" push />
    : resolve.tipo === 'emitir' ? <Botao e={botoes} texto="Emitir de novo" acao={emitir} />
    : <Botao e={botoes} texto={resolve.tipo === 'liberacao' ? 'Ver como liberar' : 'Ver como dar a procuração'} acao={irAoPasso} />;
  // Autorizada e sem nada a resolver, os dados vêm antes da situação; no computador, eles ficam na coluna do lado.
  const dadosAntes = !(nota?.proxima_coleta || recusa || ['Emitindo', 'Cancelada', 'Encerrada'].includes(situacao ?? ''));
  const dados = <DadosDaNota nota={nota} titulo={recusa || situacao === 'Emitindo' ? 'Esta Nota' : undefined} />;
  const noPainel = largo && situacao === 'Autorizada' && dadosAntes && docsComQr(nota).length > 0 && !esperando;
  const averbacao = <Averbacao nota={nota} agir={agir} />;
  const situacaoDaNota = (
    <Situacao nota={nota} agir={agir} emitir={emitir}>
      {fechado && terminouNoCte ? (
        nota?.mdfe_dela === 'falta' ? <Botao e={botoes} secundario texto="Ela não fez o MDF-e? Mude a resposta" acao={() => editar('topo')} /> : null
      ) : fechado ? (
        <>
          {principal}
          {comOTac ? <BotaoLink href={{ pathname: '/preparada', params: { nome: nota?.name } }} texto="Corrigir os dados" secundario={!!principal} /> : <Botao e={botoes} secundario={!!principal} texto="Corrigir os dados" acao={() => (paraTac ? editar('erro') : nota && perguntar(nota) ? editar('falta') : (editar(), setConferindo(true)))} />}
          {principal || comOTac ? null : <Botao e={botoes} texto="Conferir" acao={conferir} secundario />}
          {recusa && resolve?.tipo !== 'suporte' ? <LinkTexto href="/chamados" texto="Falar com o suporte" /> : null}
        </>
      ) : null}
      {situacao === 'Emitindo' ? <BotaoLink href="/notas" texto="Ver as Notas" secundario /> : null}
      {/* Cancelada ou encerrada, a Nota não tem mais o que fazer: o principal é criar a próxima (uma tela nova, não esta). */}
      {situacao === 'Cancelada' || situacao === 'Encerrada' ? <BotaoLink href="/nota" icone="camera" texto="Criar outra nota" push /> : null}
      {['Autorizada', 'Encerrada', 'Cancelada'].includes(situacao ?? '') && !paraTac ? <Botao e={botoes} secundario texto="Criar outra igual" acao={outraIgual} /> : null}
    </Situacao>
  );
  const [titulo, sub] = noConferir
    ? chamadaDoConferir(situacao)
    : soFalta ? ['Falta só isto', 'O resto veio da DANFE e do seu cadastro.']
    : nota ? chamadaDa(nota) : podeEditar && fase !== 'formulario' && !(semSinal && fase !== 'lendo' && fase !== 'lida') ? chamadaDaFase(fase, f) : [abrindo ? 'Sua Nota' : 'Criar nota'];
  const fala = noConferir ? falaDoConferir(f, nota) : fase === 'lida' && podeEditar ? falaDaLeitura(f) : nota && falaDa(nota);
  // Com o QR, o selo vai na placa dele; quando o título já diz a situação, não repete.
  const selo = situacao && !noConferir && !(enviada && sub) && !docsComQr(nota).length;

  const marca = useMarca();

  if (abrindo && !erro) return <NotaCarregando nome={nome!} />;
  return (
    <Chegou><Tela
      estreita={!enviada && !noConferir && fase === 'formulario'}
      rodape={soFalta && !largo && !fechado && !frota.abertas.length && fase === 'formulario' ? <Botao e={botoes} texto="Conferir" acao={conferir} /> : noConferir && !largo && !paraTac && !nota?.so_na_nff ? <BarraDeEmitir naBarra f={f} nota={nota} antt={antt} emitir={emitir} corrigir={editar} corrigirRntrc={corrigirRntrc} /> : undefined}
    >
      <View ref={topo}>
        <Voltar href="/notas" texto="Notas" />
      </View>
      {/* A Nota de antes da troca do certificado continua no ambiente em que nasceu. */}
      {nota?.marca && nota.marca !== marca ? <Aviso tom="info" texto={`Esta Nota: ${nota.marca}.`} /> : null}
      {guardadoAs ? (
        <View ref={confirmacao}>
          <Aviso tom="ok" texto={`Rascunho guardado neste aparelho às ${guardadoAs}.`} />
        </View>
      ) : null}
      {reaberto === 'sumiu' ? (
        <>
          <Aviso tom="info" texto="Este rascunho não está mais neste aparelho. Se o sinal voltou, ele já subiu e está nas suas Notas." />
          <BotaoLink href="/notas" texto="Ver as Notas" />
        </>
      ) : null}
      {saiu ? null : (
        <Chamada titulo={titulo} sub={sub} fala={fala}>
          {selo ? <SeloDaNota situacao={situacao} evento={nota?.evento_pedido} /> : null}
        </Chamada>
      )}

      {parada && !nota && !lendo ? (
        <Placa titulo="Você parou uma Nota no meio">
          <Texto>O que você digitou ficou neste aparelho. Se começar outra, esta sai.</Texto>
          <Botao e={botoes} texto="Continuar de onde parei" acao={continuarParada} secundario />
        </Placa>
      ) : null}
      {naoSaiu ? <Aviso tom="aviso" titulo="Da última vez, a Nota não saiu" texto={naoSaiu} /> : null}

      {saiu ? (
        <PodeSair nota={nota!} agir={agir} abrir={abrir} />
      ) : noConferir ? (
        <>
          {recusa ? situacaoDaNota : null}
          {soMdfe}
          {formulario}
          {paraTac ? null : <MdfeNaNff nota={nota} agir={agir} />}
        </>
      ) : noPainel ? (
        // O painel do computador: o QR à esquerda e, à direita, o que falta fazer, os fatos e o que já aconteceu.
        <Duas>
          <Coluna estreita>
            <QrDaNota nota={nota} agir={agir} />
          </Coluna>
          <Coluna>
            {averbacao}
            {acoes.descarga}
            <DadosDaNota nota={nota} emGrade />
            {passos}
            <CiotDaNota f={f} nota={nota} agir={agir} />
            <MdfeNaNff nota={nota} agir={agir} />
            <MdfeDaTransportadora nota={nota} agir={agir} />
            <Placa titulo="O que já aconteceu">
              <LinhaDoTempo deitada passos={passosDa(nota!)} />
            </Placa>
            {acoes.algoErrado}
            <ArquivosDaNota nota={nota!.name} versao={situacao} documentos={nota!.documentos} />
            {soMdfe}
            {formulario}
          </Coluna>
        </Duas>
      ) : enviada ? (
        <Duas>
          <Coluna>
            <QrDaNota nota={nota} agir={agir} />
            {dadosAntes ? null : situacaoDaNota}
            {averbacao}
            {acoes.descarga}
            {passos}
            <CiotDaNota f={f} nota={nota} agir={agir} />
            <MdfeNaNff nota={nota} agir={agir} />
            <MdfeDaTransportadora nota={nota} agir={agir} />
            {dadosAntes && !largo ? dados : null}
            {dadosAntes ? situacaoDaNota : null}
            {esperando && fechado ? <Botao e={botoes} texto="Corrigir os dados" acao={() => setCorrigindo(true)} secundario /> : null}
            {soMdfe}
            {formulario}
          </Coluna>
          <Coluna estreita>
            {dadosAntes && !largo ? null : dados}
            {acoes.algoErrado}
            <ArquivosDaNota nota={nota!.name} versao={situacao} documentos={nota!.documentos} />
          </Coluna>
        </Duas>
      ) : (
        <>
          {formulario}
          {passos}
          <CiotDaNota f={f} nota={nota} agir={agir} />
          {situacaoDaNota}
          {acoes.algoErrado}
        </>
      )}

      <Aviso texto={erro} />
    </Tela></Chegou>
  );
}
