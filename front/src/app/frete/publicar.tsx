import { useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoCampos, OssoPlaca } from '../../carregando';
import { Botao, Campo, Escolha } from '../../componentes';
import { comPeso, Divisao, osPares, PesoDasEntregas, type Ajustes } from '../../divisao';
import { DISTANCIA_DE_TESTE, FECHADO, MODALIDADES, O_QUE_E, POR_PERIODO, antesDeFechar, asPlacas, dia, quilos, real, type Contrato, type Detalhe, type LinhaDaDivisao } from '../../frete';
import { dinheiro, noCampo } from '../../dinheiro';
import { AsParadas, FORMAS, Par, QUEM_PAGA, SIM_NAO, TIPOS, daEntrega, doServidor, nomeDaParada as nome, parada, type Parada } from '../../parada';
import { Aviso, BotaoLink, botoes, Dados, daEscolha, e, Placa, Tela, Texto, Titulo, Trajeto, Valor } from '../../pecas';
import { useAoVoltar, useNaVolta } from '../../reler';
import { daVolta, PerguntaDaVolta, SEM_VOLTA } from '../../volta-vazia';
import { porque } from '../../mensagem';
import { novoId } from '../../servidor';

type Piso = { de: string; piso: number; distancia_km: number; distancia_de_teste?: boolean; conta: string; estadia?: Detalhe['estadia']; divisao?: LinhaDaDivisao[]; pode_dividir?: boolean };

const SEM_JANELA = { janela_inicio: '', janela_fim: '' };

type Recusa = { de: 'piso' | 'publicar'; texto: string; bloco?: number };
const BLOCOS = ['', '1. De onde sai e para onde vai?', '2. O que vai no caminhão?', '3. Quanto você paga?', '4. Como você vai pagar?', '5. Quem leva?'];
// O servidor recusa com uma frase, sem dizer o campo. As palavras são as de rota/frete/carga.py, divisao.py, prioridade.py e
// periodo.py, e a primeira linha que bate vale; a frase que não bate com nenhuma fica ao lado do botão que a pediu.
const DO_BLOCO: [RegExp, number][] = [
  [/bloqueou|dívida/i, 0],
  [/peso que sai|dentro do contrato/i, 1],
  [/prioridade|entidade|modalidade|contrato/i, 5],
  [/adiantamento|quitação|prazo para quitar|quem paga|forma de pagamento/i, 4],
  [/só pode levar um tipo|para a volta|volta vazio/i, 2],
  [/perigosa|tipo de carga|eixos|veículo|produto|NCM|peso da carga|caminhões|num caminhão só/i, 2],
  [/piso|valor|estadia|outra empresa|dividida/i, 3],
  [/CEP|UF da|município|endereço|local|janela|coleta|entrega|parada|MDF-e/i, 1],
];
const ondeCorrigir = (texto: string) => DO_BLOCO.find(([palavras]) => palavras.test(texto))?.[1];

/** Cada Carga começa com o formulário em branco. */
export default function Publicar() {
  const [quantas, setQuantas] = useState(0);
  return <Formulario key={quantas} outra={() => setQuantas(quantas + 1)} />;
}

/** Publicar Carga (#93, #127), um assunto por bloco, na ordem do desenho: a coleta e a entrega, ou várias em ordem (#115), o piso da ANTT à vista e o valor sempre expresso. Com `transbordo`, a
 *  Ocorrência que parou outro Frete (#110), já vem com a carga e a entrega dele; com `devolucao`, a da carga recusada (#111), com os
 *  dois lugares trocados. */
function Formulario({ outra }: { outra: () => void }) {
  const { contrato: doLink, transbordo, devolucao } = useLocalSearchParams<{ contrato?: string; transbordo?: string; devolucao?: string }>();
  const deOutroFrete = transbordo ?? devolucao;
  const [aQuemTrouxe, setAQuemTrouxe] = useState(false); // a primeira oferta da devolução é de quem trouxe a carga
  const [contrato, setContrato] = useState(doLink ?? '');
  const [contratos, setContratos] = useState<Contrato[]>([]); // os ativos desta Empresa (#116)
  const [motivo, setMotivo] = useState(''); // por que o Frete do contrato não fechou
  const [coletas, setColetas] = useState<Parada[]>([parada('Coleta')]);
  const [entregas, setEntregas] = useState<Parada[]>([parada('Entrega')]);
  const [pesos, setPesos] = useState<Record<string, string>>({}); // "coleta:entrega", contadas de zero, com várias Paradas (#115)
  const [ajustes, setAjustes] = useState<Ajustes>({});
  const [caminhoes, setCaminhoes] = useState('1');
  const [aceitaDividir, setAceitaDividir] = useState('0');
  const [volta, setVolta] = useState(SEM_VOLTA); // a volta vazia que a ANTT manda pagar
  const [carga, setCarga] = useState({
    tipo_carga: 'Carga Geral', eixos: '', veiculo_exigido: '', produto: '', ncm: '', peso_kg: '', valor: '', adiantamento: '',
    quem_paga: 'Remetente', forma_de_pagamento: 'PIX', prazo_dias_uteis: '', estadia_tonelada_hora: '', modalidade: doLink ? POR_PERIODO : 'Candidatura', seguro_proprio: '0', seguro_apolice: '',
    prioridade_entidade: '', prioridade_horas: '',
  });
  const [porCarregar, setPorCarregar] = useState<string[]>([]); // as coletas que o caminhão parado não fez (#115)
  const [entidades, setEntidades] = useState<string[]>([]); // vazia com a janela de prioridade desligada no Desk (#118)
  const [fechado, setFechado] = useState(false);
  const vez = useRef(0); // só vale a última leitura: a de antes pode chegar depois
  const ler = useCallback(() => {
    const minha = ++vez.current;
    const seForAUltima = <T,>(mostrar: (lido: T) => void) => (lido: T) => void (minha === vez.current && mostrar(lido));
    chamar('rota.frete.prioridade.entidades').then(seForAUltima((nomes: string[]) => (setEntidades(nomes), setFechado(false))), seForAUltima((falha: Error) => setFechado(porque(falha) === FECHADO)));
    if (deOutroFrete) return; // pelo contrato, a Viagem parada não terminaria, nem a carga recusada teria destino
    chamar('rota.frete.periodo.meus').then(seForAUltima((t: { contratos?: Contrato[] }) => setContratos((t?.contratos ?? []).filter((x) => x.ativo && x.lado === 'Contratante'))), () => undefined);
  }, [deOutroFrete]);
  useAoVoltar(ler);
  const [piso, setPiso] = useState<Piso>();
  const [combinado, setCombinado] = useState<{ de: string; valor: number; explicacao: string }>(); // o valor da Viagem pelo contrato
  const [publicada, setPublicada] = useState('');
  const envio = useRef({ de: '', id: '' });
  const [impedimento, setImpedimento] = useState(''); // do Transbordo ou da devolução, ou a leitura deles que falhou
  const [recusa, setRecusa] = useState<Recusa>();
  const blocos = useRef<Record<number, unknown>>({});
  useEffect(() => {
    // Na web, a tela vai até o que corrigir. No app instalado, quem diz onde é a frase ao lado do botão.
    if (recusa?.bloco) (blocos.current[recusa.bloco] as { scrollIntoView?: () => void } | null)?.scrollIntoView?.();
  }, [recusa]);
  const [ocupado, setOcupado] = useState(false);
  const [preenchido, setPreenchido] = useState(!deOutroFrete); // o restante da carga já está no formulário
  const chegou = useRef(!deOutroFrete); // uma vez só: outra leitura apagaria o que já foi digitado
  const lerRestante = useCallback(() => {
    if (!deOutroFrete || chegou.current) return;
    setImpedimento('');
    chamar('rota.frete.ocorrencia.restante', { ocorrencia: deOutroFrete }).then(({ entrega, coleta: c, a_quem_trouxe, impedimento: impede, rota: _rota, paradas: faltam, divisao, por_carregar, ...resto }) => {
      if (chegou.current) return;
      chegou.current = true;
      setImpedimento(impede ?? '');
      setEntregas([devolucao ? { ...daEntrega(entrega), ...SEM_JANELA } : daEntrega(entrega)]); // as janelas da ida já passaram
      if (c) setColetas([{ ...daEntrega(c), ...SEM_JANELA, tipo: 'Coleta' }]);
      if (faltam) { // o caminhão parou com mais de uma entrega por fazer (#115): a coleta é onde ele está
        setEntregas((faltam as Parada[]).map(daEntrega));
        setPesos(Object.fromEntries((divisao as LinhaDaDivisao[]).map((x) => [`0:${x.entrega - 2}`, noCampo(x.peso_kg)])));
      }
      setPorCarregar(por_carregar ?? []);
      setAQuemTrouxe(!!a_quem_trouxe);
      setCarga((atual) => ({ ...atual, ...(a_quem_trouxe ? { modalidade: 'Convite' } : {}), ...Object.fromEntries(Object.entries(resto).map(([k, v]) => [k, typeof v === 'number' ? noCampo(v) : String(v ?? '')])) }));
      setPreenchido(true);
    }, (falha: Error) => chegou.current || setImpedimento(porque(falha)));
  }, [deOutroFrete, devolucao]);
  useEffect(lerRestante, [lerRestante]);
  useNaVolta(lerRestante);

  // Outra Parada muda a ordem das linhas: a divisão e os ajustes de antes não valem mais (#115).
  useEffect(() => {
    setPiso(undefined);
    setAjustes({});
  }, [coletas.length, entregas.length]);

  const todas = [...coletas, ...entregas];
  const varias = todas.length > 2;
  const paradas = () => doServidor(todas);
  const pares = osPares(coletas.length, entregas.length);
  const peso = () => (varias ? pares.reduce((n, x) => n + (Number(dinheiro(pesos[x.chave] ?? '')) || 0), 0) : Number(dinheiro(carga.peso_kg)) || 0);
  const dividida = () => (varias ? { divisao: comPeso(pares, pesos, ajustes) } : {});
  async function agir(de: Recusa['de'], acao: () => Promise<void>) {
    setRecusa(undefined);
    setOcupado(true);
    try {
      await acao();
    } catch (falha) {
      const texto = porque(falha);
      const bloco = texto === impedimento ? 0 : ondeCorrigir(texto);
      setRecusa({ de, texto, bloco: bloco === 5 && aQuemTrouxe ? undefined : bloco });
    } finally {
      setOcupado(false);
    }
  }
  // O piso vale para esta rota, este tipo e estes eixos: mudou um deles, a conta é outra.
  const daConta = JSON.stringify([todas.map((p) => [p.cep, p.latitude, p.longitude]), carga.tipo_carga, carga.eixos, daVolta(carga.tipo_carga, volta)]);
  const verPiso = () => agir('piso', async () => {
    const conta = await chamar('rota.frete.carga.calcular_piso', { paradas: paradas(), tipo_carga: carga.tipo_carga, eixos: carga.eixos, ...daVolta(carga.tipo_carga, volta), ...dividida(), ...(varias ? { valor: dinheiro(carga.valor) } : {}) });
    setPiso({ ...conta, de: daConta });
  });
  const comPrioridade = carga.modalidade === 'Candidatura' && !!entidades.length;
  const doContrato = carga.modalidade === POR_PERIODO;
  // O preço por rota vai pelas cidades: outra Parada, outro contrato ou outro tipo de carga pede outra conta.
  const daViagem = JSON.stringify([contrato, carga.tipo_carga, daVolta(carga.tipo_carga, volta), todas.map((p) => [p.cep, p.latitude, p.longitude, p.municipio, p.uf])]);
  const combinadoVale = combinado?.de === daViagem;
  const verValor = () => agir('publicar', async () => {
    const conta = await chamar('rota.frete.periodo.calcular_valor', { contrato, paradas: paradas(), tipo_carga: carga.tipo_carga, ...daVolta(carga.tipo_carga, volta) });
    setCombinado({ ...conta, de: daViagem });
  });
  const [confirmando, setConfirmando] = useState(false); // o Transbordo termina a Viagem parada
  const podeDividir = !!piso?.pode_dividir && !deOutroFrete && !doContrato; // a chave é da equipe, desligada até o jurídico e o parceiro responderem (#117)
  // Se a resposta se perde, o mesmo formulário sai com o mesmo código, e o servidor devolve a Carga que já nasceu. Mudou algo, é outra.
  const publicar = () =>
    agir('publicar', async () => {
      const enviar = async (metodo: string, corpo: Record<string, unknown>) => {
        const de = JSON.stringify(corpo);
        if (envio.current.de !== de) envio.current = { de, id: novoId() };
        const saida = await chamar(metodo, { ...corpo, id_local: envio.current.id });
        envio.current = { de: '', id: '' };
        return saida;
      };
      if (doContrato) {
        const { tipo_carga, produto, ncm, quem_paga, seguro_apolice } = carga;
        const saida = await enviar('rota.frete.periodo.publicar', {
          contrato, paradas: paradas(), tipo_carga, produto, ncm, quem_paga, seguro_apolice, peso_kg: dinheiro(carga.peso_kg), ...dividida(), ...daVolta(carga.tipo_carga, volta),
          estadia_tonelada_hora: dinheiro(carga.estadia_tonelada_hora), seguro_proprio: Number(carga.seguro_proprio),
        });
        setMotivo(saida.motivo ?? '');
        setPublicada(saida.carga);
        return;
      }
      const nova = await enviar('rota.frete.carga.publicar', {
        ...carga, paradas: paradas(), valor: dinheiro(carga.valor), adiantamento: dinheiro(carga.adiantamento), peso_kg: dinheiro(carga.peso_kg),
        estadia_tonelada_hora: dinheiro(carga.estadia_tonelada_hora),
        seguro_proprio: Number(carga.seguro_proprio),
        ...dividida(), ...daVolta(carga.tipo_carga, volta),
        ...(!deOutroFrete && Number(caminhoes) !== 1 ? { caminhoes } : {}),
        ...(podeDividir && aceitaDividir === '1' ? { aceita_dividir: 1 } : {}),
        ...(transbordo ? { transbordo } : devolucao ? { devolucao } : {}),
        ...(comPrioridade ? {} : { prioridade_entidade: undefined, prioridade_horas: undefined }),
      });
      setPublicada(nova.name);
    });

  const valor = Number(dinheiro(carga.valor)) || 0;
  const pisoVale = piso?.de === daConta;
  const abaixo = !!piso && pisoVale && valor > 0 && valor < piso.piso && !(podeDividir && aceitaDividir === '1'); // dividindo, o piso se confere na viagem inteira
  const modalidades = [...MODALIDADES, ...(contratos.length || doLink || doContrato ? [POR_PERIODO] : [])];
  // O que a pessoa confere antes de publicar: só o que ela já escreveu.
  const paraOnde = doContrato ? 'A Carga vira Frete direto no contrato, fora do Mural.'
    : aQuemTrouxe ? 'A oferta vai para quem trouxe a carga, fora do Mural.'
    : carga.modalidade === 'Convite' ? 'A Carga não aparece no Mural: só quem você convidar recebe.'
    : comPrioridade && carga.prioridade_entidade ? `O valor e as datas aparecem no Mural: primeiro para os membros de ${carga.prioridade_entidade}, depois para todos.`
    : 'O valor e as datas aparecem para todos no Mural.';
  const adiantado = Number(dinheiro(carga.adiantamento)) || 0;
  const prazo = carga.prazo_dias_uteis.trim() === '' ? ' à vista' : Number(carga.prazo_dias_uteis) ? ` em até ${carga.prazo_dias_uteis} dias úteis` : ' à vista';
  const conferir = ([
    ['Paradas', varias ? `${coletas.length === 1 ? '1 coleta' : `${coletas.length} coletas`} e ${entregas.length === 1 ? '1 entrega' : `${entregas.length} entregas`}` : ''],
    ['Carga', [carga.produto.trim(), peso() ? quilos(peso()) : ''].filter(Boolean).join(', ')],
    ['Veículo', doContrato ? '' : [carga.veiculo_exigido.trim(), carga.eixos && `${carga.eixos} eixos`].filter(Boolean).join(', ')],
    ['Pagamento', doContrato || !valor || adiantado > valor ? '' : `${adiantado ? `Adiantamento de ${real(adiantado)} e ` : ''}${real(valor - adiantado)}${prazo}, por ${carga.forma_de_pagamento}`],
    ['Quem leva', aQuemTrouxe ? '' : carga.modalidade],
  ] as [string, string][]).filter(([, dado]) => dado);
  const semLocal = [...coletas.map((p, i) => [p, nome('coleta', coletas.length, i)] as const), ...entregas.map((p, i) => [p, nome('entrega', entregas.length, i)] as const)]
    .filter(([p]) => p.latitude === undefined || p.longitude === undefined).map(([, qual]) => `da ${qual}`);

  const bloco = (n: number) => ({ titulo: BLOCOS[n], recusa: recusa?.bloco === n ? recusa.texto : '', ao: (v: unknown) => void (blocos.current[n] = v) });
  /** Ao lado do botão que foi recusado: a frase do servidor, ou em que bloco ela está. */
  const juntoDe = (de: Recusa['de'], oQueHouve: string) =>
    recusa?.de !== de ? '' : !recusa.bloco ? recusa.texto : `${oQueHouve} Corrija em "${BLOCOS[recusa.bloco]}". O que você escreveu continua aqui.`;
  const campo = (rotulo: string, chave: keyof typeof carga, extra = {}) => <Campo e={botoes} rotulo={rotulo} valor={carga[chave]} mudar={(v) => setCarga({ ...carga, [chave]: v })} {...extra} />;

  const titulo = <Titulo>{transbordo ? 'Transbordo' : devolucao ? 'Devolução da carga recusada' : 'Publicar Carga'}</Titulo>;
  if (fechado) return <Tela estreita>{titulo}<Aviso texto={FECHADO} /></Tela>;
  if (!preenchido)
    return (
      <Tela estreita>
        {titulo}
        <Aviso texto={impedimento} />
        {impedimento ? <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={lerRestante} /> : <Carregando oque="Buscando o restante da carga"><OssoPlaca><OssoCampos n={4} /></OssoPlaca></Carregando>}
      </Tela>
    );
  if (publicada && doContrato)
    return (
      <Tela estreita>
        <Titulo>{motivo ? 'O Frete ainda não fechou' : 'Frete fechado'}</Titulo>
        <Aviso texto={motivo} />
        <Aviso tom={motivo ? 'info' : 'ok'} texto={motivo ? 'A Carga ficou guardada, fora do Mural. Tente fechar de novo pelo Detalhe da Carga.' : 'A Carga virou Frete direto no contrato, e quem leva foi avisado.'} />
        <BotaoLink href={{ pathname: '/frete/carga', params: { c: publicada } }} texto="Abrir a Carga" icone="package" />
      </Tela>
    );
  if (publicada)
    return (
      <Tela estreita>
        <Titulo>Carga publicada</Titulo>
        <Aviso tom="ok" texto={aQuemTrouxe ? 'A oferta foi para quem trouxe a carga. Se a pessoa recusar, o app avisa, e você escolhe outro caminho na Ocorrência.' : carga.modalidade === 'Convite' ? `A Carga ${publicada} não aparece no Mural. Abra em Minhas Cargas e convide quem vai levar.` : `A Carga ${publicada} já está no Mural.`} />
        {!aQuemTrouxe && carga.modalidade !== 'Convite' && (
          // Com prioridade, o servidor não avisa: o aviso diria à Empresa que há um membro da Entidade (rota/frete/contratacao.py).
          <Texto>{comPrioridade && carga.prioridade_entidade ? 'Os candidatos aparecem todos juntos em Minhas Cargas, depois do dobro das horas de prioridade. Até lá, o app não avisa de candidatura.' : 'Avisamos quando alguém aceitar ou se candidatar.'}</Texto>
        )}
        <BotaoLink href="/frete/minhas" texto="Ver Minhas Cargas" icone="package" />
        {!deOutroFrete && <Botao e={botoes} secundario texto="Publicar outra Carga" acao={outra} />}
      </Tela>
    );
  return (
    <Tela estreita>
      {titulo}
      <Aviso texto={impedimento} />
      {!!transbordo && (
        <Aviso tom="aviso" texto="O restante da carga segue em outro Frete, com outro transportador, outro CIOT, outro CT-e e outro MDF-e. Na coleta, informe onde o caminhão parou. Ao publicar, a Viagem parada termina com o que foi feito: você paga as entregas feitas e o trecho rodado, e não consegue desfazer. O seu contador diz se é redespacho." />
      )}
      {!!transbordo && !!porCarregar.length && <Aviso tom="aviso" texto={`O caminhão parado não chegou a carregar em ${porCarregar.join(' e ')}. O Transbordo leva só o que está nele: publique o resto numa Carga nova.`} />}
      {!!devolucao && (
        <Aviso
          tom="aviso"
          texto={`A carga recusada volta em outro Frete, com outro CIOT, outro CT-e e outro MDF-e, e você paga por ele, no piso ou acima. ${aQuemTrouxe ? 'A primeira oferta é de quem trouxe a carga, que pode recusar.' : 'Quem trouxe a carga não vai levar: escolha outro caminhão.'} Informe quando buscar e quando entregar.${carga.peso_kg ? ' Se recusaram só uma parte, mude o peso.' : ''} O seu contador diz qual Nota acompanha a volta.`}
        />
      )}

      <Bloco {...bloco(1)}>
        <Texto apoio>Todas as coletas vêm antes da primeira entrega.</Texto>
        <AsParadas tipo="Coleta" lista={coletas} mudar={setColetas} fixas={!!deOutroFrete} />
        <AsParadas tipo="Entrega" lista={entregas} mudar={setEntregas} fixas={!!deOutroFrete} />
        {varias && <PesoDasEntregas coletas={coletas.length} entregas={entregas.length} pesos={pesos} mudar={setPesos} />}
      </Bloco>

      <Bloco {...bloco(2)}>
        <Escolha e={daEscolha} rotulo="Tipo de carga" opcoes={TIPOS} valor={carga.tipo_carga} mudar={(tipo_carga) => setCarga({ ...carga, tipo_carga })} />
        <PerguntaDaVolta tipo={carga.tipo_carga} valor={volta} mudar={setVolta} />
        {campo('Produto', 'produto')}
        <Par>
          {campo('NCM', 'ncm', { keyboardType: 'number-pad' })}
          {!varias && campo('Peso (kg)', 'peso_kg', { formato: 'numero' })}
        </Par>
        <Texto apoio>NCM é o código do produto na NF-e, com 8 números.</Texto>
        {!doContrato && (
          <Par>
            {campo('Veículo exigido', 'veiculo_exigido')}
            {campo('Eixos do veículo', 'eixos', { keyboardType: 'number-pad' })}
          </Par>
        )}
        {!deOutroFrete && !doContrato && (
          <>
            <Campo e={botoes} rotulo="Quantos caminhões" valor={caminhoes} mudar={setCaminhoes} keyboardType="number-pad" />
            {Number(caminhoes) > 1 && <Texto apoio>Cada caminhão é um Frete. O peso, o valor e o adiantamento são de cada um, e a Carga continua aberta até fechar todos.</Texto>}
          </>
        )}
        <Escolha e={daEscolha} rotulo="Tem seguro próprio da carga" opcoes={SIM_NAO} valor={carga.seguro_proprio} mudar={(seguro_proprio) => setCarga({ ...carga, seguro_proprio })} />
        {carga.seguro_proprio === '1' && campo('Apólice do seguro próprio', 'seguro_apolice')}
      </Bloco>

      <Bloco {...bloco(3)}>
        {doContrato ? <Texto>O valor é o do contrato: o maior entre o preço combinado e o piso da ANTT da rota no dia do CIOT. O caminhão e o pagamento também são os do contrato.</Texto> : (
          <>
            <Botao e={botoes} secundario icone="banknote" texto="Ver o piso da ANTT" acao={verPiso} ocupado={ocupado} />
            {recusa?.bloco !== 3 && <Aviso texto={juntoDe('piso', 'O piso não foi calculado.')} />}
            {!!piso && pisoVale && <Aviso tom="info" texto={`Piso da ANTT para esta rota: ${real(piso.piso)} (${piso.conta}).`} />}
            {!!piso?.distancia_de_teste && pisoVale && <Aviso tom="aviso" texto={DISTANCIA_DE_TESTE} />}
            {!!piso && !pisoVale && <Aviso tom="aviso" texto="A rota, o tipo de carga ou os eixos mudaram depois da conta. Veja o piso de novo." />}
            {campo('Valor do frete (R$)', 'valor', { formato: 'dinheiro' })}
            <Texto apoio>O valor aparece no anúncio sempre com "mais IBS e CBS, se houver".</Texto>
            {abaixo && (
              <Aviso titulo={recusa?.bloco === 3 ? undefined : 'O valor está abaixo do piso'} texto={`Para esta rota, o mínimo é ${real(piso.piso)}. O anúncio não sai abaixo dele.`}>
                <Botao e={botoes} secundario texto={`Usar ${real(piso.piso)}`} acao={() => setCarga({ ...carga, valor: noCampo(piso.piso.toFixed(2)) })} />
              </Aviso>
            )}
            {varias && <Texto apoio>Escreva o valor e toque em Ver o piso da ANTT para conferir a divisão entre as entregas.</Texto>}
            {varias && !!piso?.divisao && <Divisao linhas={piso.divisao} paradas={todas} ajustes={ajustes} mudar={setAjustes} />}
          </>
        )}
        {podeDividir && (
          <>
            <Escolha e={daEscolha} rotulo="Aceita dividir o caminhão com a carga de outra Empresa" opcoes={SIM_NAO} valor={aceitaDividir} mudar={setAceitaDividir} />
            {aceitaDividir === '1' && <Texto apoio>O valor pode ficar abaixo do piso da sua rota, porque o piso se confere na viagem inteira. Se o caminhão for só com a sua carga, você completa até o piso, ou quem leva pode desistir sem culpa. De cada Empresa, a outra só sabe que há mais uma carga e o horário ocupado.</Texto>}
          </>
        )}
        {campo('Estadia por tonelada e hora (R$), se combinada', 'estadia_tonelada_hora', { formato: 'dinheiro' })}
        <Texto apoio>É o que se paga quando o caminhão espera mais de 5 horas. Em branco, vale o valor da ANTT. Pode ser maior, nunca menor. A conta usa a capacidade total do caminhão que levar, e não o peso da Carga.</Texto>
        {!!piso?.estadia && (
          <Texto apoio>{antesDeFechar({ ...piso.estadia, valor_tonelada_hora: Math.max(piso.estadia.valor_tonelada_hora, Number(dinheiro(carga.estadia_tonelada_hora)) || 0) }, peso())}</Texto>
        )}
      </Bloco>

      <Bloco {...bloco(4)}>
        {!doContrato && (
          <>
            {campo('Adiantamento (R$)', 'adiantamento', { formato: 'dinheiro' })}
            <Texto apoio>Sem adiantamento, digite 0. No Aceite imediato, o adiantamento e o prazo são obrigatórios.</Texto>
            {campo('Prazo para pagar (dias úteis, no máximo 30)', 'prazo_dias_uteis', { keyboardType: 'number-pad' })}
            <Escolha e={daEscolha} rotulo="Forma de pagamento" opcoes={FORMAS} valor={carga.forma_de_pagamento} mudar={(forma_de_pagamento) => setCarga({ ...carga, forma_de_pagamento })} />
          </>
        )}
        <Escolha e={daEscolha} rotulo="Quem paga o frete" opcoes={QUEM_PAGA} valor={carga.quem_paga} mudar={(quem_paga) => setCarga({ ...carga, quem_paga })} />
      </Bloco>

      {!aQuemTrouxe && (
        <Bloco {...bloco(5)}>
          <View>
            {modalidades.map((m) => <Texto key={m} apoio>{`${m}: ${O_QUE_E[m]}`}</Texto>)}
          </View>
          <Escolha e={daEscolha} rotulo="Modalidade" opcoes={Object.fromEntries(modalidades.map((m) => [m, m]))} valor={carga.modalidade} mudar={(modalidade) => setCarga({ ...carga, modalidade })} />
          {doContrato && <Escolha e={daEscolha} rotulo="Contrato" opcoes={Object.fromEntries(contratos.map((x) => [x.name, `${x.contratado.nome}, ${asPlacas(x.placas)}, até ${dia(x.termina_em)}`]))} valor={contrato} mudar={setContrato} />}
          {comPrioridade && (
            <>
              <Escolha
                e={daEscolha}
                rotulo="Mostrar primeiro aos membros de uma Entidade"
                opcoes={{ '': 'Não, a todos de uma vez', ...Object.fromEntries(entidades.map((nome) => [nome, nome])) }}
                valor={carga.prioridade_entidade}
                mudar={(prioridade_entidade) => setCarga({ ...carga, prioridade_entidade })}
              />
              {!!carga.prioridade_entidade && (
                <>
                  {campo('Horas de prioridade (de 1 a 24)', 'prioridade_horas', { keyboardType: 'number-pad' })}
                  <Texto apoio>Você só vê os candidatos depois do dobro desse tempo, todos juntos: o app não diz quem é membro.</Texto>
                </>
              )}
            </>
          )}
        </Bloco>
      )}

      <View role="group" aria-label="Confira antes de publicar">
        <Placa titulo="Confira antes de publicar">
          <Texto>{paraOnde}</Texto>
          {doContrato && !combinadoVale && <Texto apoio>Toque em Ver o valor da Viagem para conferir antes de fechar.</Texto>}
          {doContrato && !!combinado && combinadoVale && (
            <>
              <Valor>{real(combinado.valor)}</Valor>
              <Aviso tom="info" texto={combinado.explicacao} />
            </>
          )}
          {!doContrato && valor > 0 && (
            <View>
              <Valor>{real(valor)}</Valor>
              <Text style={e.apoio}>{`Mais IBS e CBS, se houver${Number(caminhoes) > 1 && !deOutroFrete ? `. Para cada um dos ${caminhoes} caminhões` : ''}`}</Text>
            </View>
          )}
          <Trajeto de={ponta(coletas[0])} para={ponta(entregas[entregas.length - 1])} />
          <Dados linhas={conferir} />
          <Aviso tom="aviso" texto={semLocal.length ? `Falta confirmar no mapa o local ${emLista(semLocal)}.` : ''} />
        </Placa>
      </View>
      <Aviso texto={juntoDe('publicar', doContrato && !combinadoVale ? 'O valor não foi calculado.' : 'A Carga não foi publicada.')} />
      {doContrato && !combinadoVale ? <Botao e={botoes} icone="banknote" texto="Ver o valor da Viagem" acao={verValor} ocupado={ocupado} /> : (
        transbordo && !confirmando ? <Botao e={botoes} icone="send" texto="Publicar o Transbordo" acao={() => setConfirmando(true)} ocupado={ocupado} /> : <>
          {!!transbordo && <Text role="alert" style={e.texto}>Ao publicar, a Viagem parada termina com o que foi feito: você paga as entregas feitas e o trecho rodado, e não consegue desfazer. Quer mesmo publicar?</Text>}
          <Botao e={botoes} icone="send" texto={transbordo ? 'Sim, publicar e terminar a Viagem parada' : doContrato ? 'Fechar o Frete pelo contrato' : aQuemTrouxe ? 'Oferecer a quem trouxe a carga' : carga.modalidade === 'Convite' ? 'Publicar para convidar' : 'Publicar no Mural'} acao={publicar} ocupado={ocupado} />
          {!!transbordo && <Botao secundario e={botoes} texto="Voltar" acao={() => setConfirmando(false)} ocupado={ocupado} />}
        </>
      )}
    </Tela>
  );
}

const emLista = (partes: string[]) => [partes.slice(0, -1).join(', '), ...partes.slice(-1)].filter(Boolean).join(' e ');
const ponta = (p: Parada) => ({ nome: p.municipio.trim() ? `${p.municipio.trim()}/${p.uf || '?'}` : `${p.tipo} sem município`, sub: p.janela_inicio && p.janela_fim ? `De ${p.janela_inicio} até ${p.janela_fim}` : undefined });

/** Um assunto do formulário, com a recusa do servidor em cima do que corrigir. */
const Bloco = ({ titulo, recusa, ao, children }: { titulo: string; recusa: string; ao: (v: unknown) => void; children: ReactNode }) => (
  <View role="group" aria-label={titulo} ref={ao}>
    <Placa titulo={titulo}>
      <Aviso texto={recusa} />
      {children}
    </Placa>
  </View>
);
