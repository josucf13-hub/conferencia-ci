import { Link, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { Linking, Pressable, Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { escolherArquivo } from '../arquivo';
import { AvisoDaInscricao, CAMPOS_SIMPLES, doSimples, ENDERECO, ENDERECO_CHAVES, OpcaoDoAutonomo, REGIME, RegimeDoSimples, semZero, SIMPLES, TiposDoVeiculo } from '../cadastro';
import { CampoCidade, CampoEstado } from '../cidade';
import { Botao, Campo, Escolha, estilos, Opcao } from '../componentes';
import { AutorizarEntidade, doConvite } from '../entidade';
import { emNumero } from '../dinheiro';
import { mudarMarca } from '../marca';
import { alvo } from '../tema';
import { LiberacaoDoCNPJ } from '../liberacao';
import { CampoBanco, CampoSeguradora } from '../lista-oficial';
import { completar } from '../preencher';
import { faltaNoCadastro, lerProntidao } from '../para-emitir';
import { CertificadoDoParceiro } from '../parceiros';
import { SuspensaoDoEmitente } from '../suspensao';
import { Aviso, Chamada, documento, Lembretes, LinhaDoTempo, LinhaLink, Placa, Recolhido, Selo, Tela, Texto, Titulo, Voltar } from '../pecas';
import { AparelhoNovo, CampoPin, MeuAparelho } from '../pin';
import { UmDocumento, type Ver } from '../um-documento';
import { VinculoPAA } from '../vinculo';
import { porque } from '../mensagem';
import { ACEITE_DO_A1, AceiteDoTeste, CaixaDoCertificado } from '../termos';
import * as br from '../formatos';

const CONFIRMAR_REMOCAO = 'Remover o certificado? A chave é apagada na hora e não volta. Para emitir de novo, você envia o arquivo outra vez.';

type Cadastro = {
  caminhoneiro: null | { name?: string; nome?: string; celular?: string; rntrc?: string; rntrc_do_cnpj?: string; pix?: string; banco?: string; agencia?: string; caminho?: string; entidade_origem?: string; aviso_cnta?: number };
  veiculos: { name: string; tipo: string; placa: string; tara: number; tp_rod?: string | null }[];
  apolice: null | { seguradora: string; seguradora_cnpj: string; apolice: string };
  cnta_ativa: boolean;
  nfse_do_cpf?: 'certificado' | 'procuração' | null; // como a NFS-e de quem só tem CPF sai com a CNTA fechada
  aviso_email?: string; // para onde vai o aviso de abertura da CNTA
  aviso_rntrc?: string | null; // Caminhoneiro com CNPJ: o RNTRC tem de ser o da empresa (#54); autônomo: o RNTRC é de outro (54c)
  rntrc_conferido?: boolean | null; // pela Tabela do RNTRC da ANTT; null: não deu para conferir
};
type Caminho = { caminho: string; titulo: string; explicacao: string; aberto: boolean };
const NUMERACAO = ['serie_cte', 'ultimo_numero_cte', 'serie_mdfe', 'ultimo_numero_mdfe'] as const;
type Emitente = { cnpj: string | null; razao_social: string; regime?: string; inscricao_estadual?: string | null; inscricao_municipal?: string | null; regime_regular_ibscbs?: number } &
  Record<(typeof NUMERACAO)[number], number> & Partial<Record<(typeof SIMPLES)[number], number>> &
  Partial<Record<(typeof ENDERECO_CHAVES)[number], string | null>>;
type MeuCertificado = {
  marca?: string | null; // o ambiente em que este certificado emite
  emitente: null | Emitente;
  certificado: null | { situacao: string; tipo: string; validade: string; dias_para_vencer: number; renovar: boolean; arquivo?: string | null; enviado_em?: string };
  certificadora: null | { url: string; instrucao: string };
  teste?: string | null;
  aviso?: string | null; // a chave de outro CNPJ da conta ainda guardada
};

// As partes que o menu do computador abre sozinhas, com o título de cada tela.
const SO = { caminhao: 'Caminhão', rntrc: 'RNTRC', seguro: 'Seguro da carga' };
// O primeiro cadastro de quem tem CNPJ, uma parte por vez. Depois de salvo, a tela mostra tudo junto.
const PASSOS = ['Certificado', 'Você', 'Caminhão', 'Seguro'];
// O MEI leva o CPF ou a raiz do CNPJ na razão social: tirados os números, sobra o nome da pessoa. Nome de empresa não serve.
const nomeNoMei = (razao: string) => (/^[\d.]{8,10}\s|\s\d{11}$/.test(razao) ? razao.replace(/^[\d.]+\s+|\s+\d{11}$/g, '') : '');
const CADASTRO_ABERTO = 'cadastro-aberto'; // no localStorage: de quem é o cadastro guiado que ainda não terminou
const CPF_FECHADO = 'Só com CPF: dá para emitir hoje';

export default function Documentos() {
  const { ver, volta, passo: pedido, cpf } = useLocalSearchParams<{ ver?: Ver | keyof typeof SO; volta?: string; passo?: string; cpf?: string }>(); // um documento só, aberto de Início e de Eu
  const umaParte = ver && ver in SO ? (ver as keyof typeof SO) : undefined; // aberta do menu do computador
  const [cadastro, setCadastro] = useState<Cadastro>();
  const [caminhos, setCaminhos] = useState<Caminho[]>([]);
  const [entidades, setEntidades] = useState<string[]>([]);
  const [caminho, setCaminho] = useState('');
  const [campos, setCampos] = useState({ nome: '', celular: '', rntrc: '', rntrc_do_cnpj: '', entidade_origem: '', pix: '', banco: '', agencia: '' });
  const [apolice, setApolice] = useState({ seguradora: '', seguradora_cnpj: '', apolice: '' });
  const [veiculo, setVeiculo] = useState<Record<string, string>>({ tipo: 'Tração' });
  const router = useRouter();
  const [passoAberto, setPassoAberto] = useState<number | undefined>(Number(pedido) || undefined); // o Início manda ao do caminhão
  const [emitiuFora, setEmitiuFora] = useState<string>();
  const [aviso, setAviso] = useState('');
  const [onde, setOnde] = useState(''); // junto de qual botão; vazio: no topo
  const [meu, setMeu] = useState<MeuCertificado>();
  const [aceite, setAceite] = useState(false);
  const [termo, setTermo] = useState(false);
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [emitente, setEmitente] = useState<Record<string, string>>({});
  const [confirmar, setConfirmar] = useState('');
  const [erro, setErro] = useState('');
  const [esteAparelho, setEsteAparelho] = useState(true);
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const [pin, setPin] = useState('');
  const { entidade: convite } = useLocalSearchParams<{ entidade?: string }>();
  const [autoriza, setAutoriza] = useState(false);

  function aplicar(novo: Cadastro) {
    setCadastro(novo);
    if (novo.apolice) setApolice(novo.apolice);
    const c = novo.caminhoneiro;
    if (c) {
      setCaminho(c.caminho ?? '');
      setCampos({
        nome: c.nome ?? '', celular: c.celular ?? '', rntrc: c.rntrc ?? '', rntrc_do_cnpj: c.rntrc_do_cnpj ?? '', entidade_origem: c.entidade_origem ?? '',
        pix: c.pix ?? '', banco: c.banco ?? '', agencia: c.agencia ?? '',
      });
    }
  }

  async function aplicarCertificado(novo: MeuCertificado) {
    setMeu(novo);
    mudarMarca(novo.marca);
    await verAparelho(await chamar('rota.nucleo.aparelho.meu_aparelho'));
    const e = novo.emitente;
    const campos = ['regime', 'inscricao_estadual', ...CAMPOS_SIMPLES, ...NUMERACAO, ...ENDERECO_CHAVES];
    if (!e) return;
    const carregado = Object.fromEntries(campos.map((c) => [c, String(e[c as keyof Emitente] ?? '')]));
    setEmitente(semZero(carregado));
    if (e.cnpj) {
      setCaminho((atual) => atual || 'Certificado próprio'); // saiu depois do certificado: volta no passo seguinte, sem perguntar de novo
      setCampos((atual) => ({ ...atual, nome: atual.nome || nomeNoMei(e.razao_social) }));
    }
    // Sem endereço ainda: o do cadastro do CNPJ na Receita entra, com o regime, para a pessoa conferir.
    if (e.cnpj && !e.logradouro) {
      const achou = await completar('cnpj', e.cnpj, [...ENDERECO_CHAVES, 'regime'], 'cnpj');
      if (achou) setEmitente(achou.campos);
    }
  }

  async function verAparelho(meu: MeuAparelho) {
    setAparelho(meu);
    setEsteAparelho(!!meu.chave_publica && meu.chave_publica === (await chavePublica()));
  }

  // `de`: o botão que pediu. A resposta aparece junto dele (recado), e não no topo, longe de quem tocou.
  async function agir(acao: () => Promise<Cadastro | void>, ok = '', de = '') {
    setOnde(de);
    setErro('');
    setAviso('');
    try {
      const novo = await acao();
      if (novo) aplicar(novo);
      setAviso(ok);
      return true;
    } catch (e) {
      setErro(porque(e));
      return false;
    }
  }

  useEffect(() => {
    agir(async () => {
      setCaminhos(await chamar('rota.nucleo.cadastro.caminhos'));
      setEntidades(await chamar('rota.nucleo.cadastro.listar_entidades'));
      await aplicarCertificado(await chamar('rota.nucleo.certificado.meu_certificado'));
      aplicar(await chamar('rota.nucleo.cadastro.meu_cadastro'));
      const convidou = await doConvite(convite);
      if (convidou) escolherEntidade(convidou);
    });
  }, []);

  const escolherEntidade = (entidade_origem: string) => {
    setCampos((c) => ({ ...c, entidade_origem }));
    setAutoriza(false); // a autorização é de uma Entidade só
  };
  const entidadeNova = !!campos.entidade_origem && campos.entidade_origem !== cadastro?.caminhoneiro?.entidade_origem;

  useEffect(() => setErro(''), [campos, emitente, veiculo, apolice, pfx, senha, pin, termo, aceite]); // mexeu no que faltava: a recusa antiga sai

  const lido = !!cadastro;
  useEffect(() => {
    if (cpf && lido) setCaminho('CNTA'); // veio do "Não tenho CNPJ": abre no Só tenho CPF, mesmo com outra escolha guardada
  }, [cpf, lido]);

  const numeracaoSalva = Object.fromEntries(NUMERACAO.map((c) => [c, String(meu?.emitente?.[c] ?? '')]));
  const numerou = !!(meu?.emitente?.ultimo_numero_cte || meu?.emitente?.ultimo_numero_mdfe); // já há número: nada a perguntar
  const fechado = caminho === 'CNTA' && !cadastro?.cnta_ativa;
  const rntrcSalvo = !!cadastro?.caminhoneiro?.rntrc && campos.rntrc === cadastro.caminhoneiro.rntrc; // a conferência é do RNTRC salvo
  // Quem parou no meio volta ao passo em que estava. O do seguro é opcional: só este aparelho sabe que ele ficou aberto.
  const quem = cadastro?.caminhoneiro?.name;
  const tracao = cadastro?.veiculos?.find((v) => v.tipo === 'Tração');
  const faltaVeiculo = !tracao || (tracao.tp_rod === '03' && !cadastro?.veiculos?.some((v) => v.tipo === 'Reboque'));
  const emAberto = !!quem && globalThis.localStorage?.getItem(CADASTRO_ABERTO) === quem;
  // Da Nota sem `ver`, o caminhão e o RNTRC já estão lá: o que falta é o certificado ou os dados do emitente.
  const parado = !emAberto ? undefined : volta ? (meu?.certificado?.situacao === 'Ativo' ? 2 : 1) : faltaVeiculo ? 3 : 4;
  const passo = !ver && caminho === 'Certificado próprio' && meu && cadastro
    ? passoAberto ?? (cadastro.caminhoneiro ? parado : meu.certificado?.situacao === 'Ativo' ? 2 : 1)
    : undefined;
  const topo = useRef<ComponentRef<typeof View>>(null);
  const irPara = (n: number) => {
    setPassoAberto(n);
    setOnde('');
    (topo.current as unknown as HTMLElement | null)?.scrollIntoView?.(); // cada passo começa do alto
  };
  // Veio da Nota nova: pede o que ainda falta e volta para ela, que ficou aberta por baixo.
  const voltarParaANota = () => (router.canGoBack() ? router.back() : router.replace('/nota'));
  const seguirParaANota = async () => {
    const falta = faltaNoCadastro(await lerProntidao().catch(() => undefined));
    if (!falta?.ver) return voltarParaANota();
    setAviso('');
    router.setParams({ ver: falta.ver });
    irPara(1);
  };
  const salvar = async () => {
    const guardou = await agir(
      async () => {
        if (passo && meu?.emitente) await gravarEmitente();
        await chamar('rota.nucleo.cadastro.salvar_caminhoneiro', {
          caminho, ...campos, entidade_aceite: entidadeNova && autoriza ? 1 : 0,
          ...(fechado && entidadeNova ? { entidade_origem: undefined } : {}), // com o caminho fechado a tela não mostra a escolha
        });
        const novo: Cadastro = await chamar('rota.nucleo.cadastro.meu_cadastro');
        if (passo && novo.caminhoneiro?.name) globalThis.localStorage?.setItem(CADASTRO_ABERTO, novo.caminhoneiro.name);
        return novo;
      },
      fechado ? 'Cadastro salvo. Se a CNTA abrir a emissão, avisamos. Ainda não há data.' : 'Cadastro salvo.',
      'cadastro',
    );
    if (guardou && volta) return seguirParaANota();
    if (guardou && passo) irPara(3);
  };
  async function escolherPfx() {
    const arquivo = await escolherArquivo();
    if (arquivo) setPfx({ nome: arquivo.nome, base64: arquivo.base64.split(',').pop() as string });
  }
  const enviarCertificado = async () => {
    const guardou = await agir(async () => {
      // O arquivo e a senha vão só no corpo do POST e saem da memória da tela logo depois. Os nomes em inglês
      // fazem o Frappe mascarar os dois no traceback com variáveis.
      // Este aparelho passa a ser o que emite: vai só a chave pública do par guardado no navegador.
      if (!termo) throw new Error(ACEITE_DO_A1);
      const pin_secret = pin || undefined;
      const chave_aparelho = await chavePublica(true);
      const novo = await chamar('rota.nucleo.certificado.enviar', { pfx_secret: pfx?.base64, password: senha, chave_aparelho, pin_secret, arquivo: pfx?.nome, aceite_do_termo: 1, ...(meu?.teste ? { aceite_do_teste: aceite ? 1 : 0 } : {}) });
      setPfx(undefined);
      setSenha('');
      setPin('');
      await aplicarCertificado(novo);
    }, 'Certificado conferido e guardado.', 'certificado');
    if (guardou) setOnde(''); // o envio sai da tela, e a situação do certificado fica no topo
    if (guardou && passo) irPara(2);
  };
  // A mesma porta para os dois caminhos: do autônomo o servidor só aceita o endereço.
  const gravarEmitente = async () => {
    const dados = {
      ...emitente,
      ...Object.fromEntries(NUMERACAO.map((c) => [c, emNumero(emitente[c])])),
      ...doSimples(emitente),
    };
    await aplicarCertificado(await chamar('rota.nucleo.certificado.salvar_emitente', dados));
  };
  const salvarEmitente = (de = 'emitente') => agir(gravarEmitente, 'Dados do emitente salvos.', de);
  const mudarEndereco = (c: string) => (v: string) => {
    setEmitente((atual: Record<string, string>) => ({ ...atual, [c]: v }));
    completar(c, v, ENDERECO_CHAVES).then((achou) => achou && setEmitente(achou.campos)); // o CEP preenche o resto
  };
  const camposEndereco = ENDERECO.map(([c, rotulo]) => c === 'municipio' ? (
    <CampoCidade key={c} rotulo={rotulo} valor={emitente[c]} uf={emitente.uf} mudar={(municipio, uf) => (mudarEndereco('municipio')(municipio), mudarEndereco('uf')(uf))} />
  ) : <Campo key={c} rotulo={rotulo} valor={emitente[c]} mudar={mudarEndereco(c)} formato={c === 'cep' ? 'cep' : undefined} {...(c === 'numero' ? { keyboardType: 'number-pad' } : null)} />);
  const remover = (confirmado: boolean) =>
    agir(async () => {
      const resposta = await chamar('rota.nucleo.certificado.remover', { confirmar: confirmado ? 1 : 0 });
      setConfirmar(resposta.confirmar ?? '');
      if (!resposta.confirmar) await aplicarCertificado(resposta);
    }, '', 'remover');
  const recado = (de: string) => (de === onde ? (
    <>
      <Aviso texto={erro} />
      <Aviso texto={aviso} tom="ok" />
    </>
  ) : null);
  const certificado = meu?.certificado;
  // Um só botão principal por tela: com o envio do certificado à vista, ele é o principal e Salvar cadastro fica de contorno.
  const certificadoPendente = caminho === 'Certificado próprio' && !!meu && (!certificado || certificado.renovar || !esteAparelho);
  const ufDaPlaca = veiculo.uf ?? emitente.uf ?? ''; // a do endereço, até a pessoa mudar
  const temReboque = cadastro?.veiculos?.some((v) => v.tipo === 'Reboque');
  const temCaminhao = cadastro?.veiculos?.some((v) => v.tipo === 'Tração');
  const incluir = async () => {
    const cavalo = veiculo.tipo === 'Tração' && veiculo.tp_rod === '03' && !temReboque;
    const guardou = await agir(() => chamar('rota.nucleo.cadastro.salvar_veiculo', { ...veiculo, uf: ufDaPlaca, tara: emNumero(veiculo.tara), cap_kg: emNumero(veiculo.cap_kg) || null, eixos: emNumero(veiculo.eixos) || null }), 'Veículo salvo.', 'veiculo');
    if (!guardou) return;
    setVeiculo({ tipo: cavalo ? 'Reboque' : 'Tração' }); // o cavalo não emite sem o reboque: ele é o próximo
    if (volta && !cavalo) return seguirParaANota();
    if (passo && !cavalo) irPara(4);
  };

  const envio = (
    <>
      <View>
        <Text style={estilos.rotulo}>Arquivo do certificado</Text>
        <Text style={estilos.ajuda}>Termina em .pfx ou .p12</Text>
        {pfx ? <LinhaLink icone="file-check" tom="ok" titulo={pfx.nome} sub="Toque para trocar o arquivo" acao={escolherPfx} /> : <Botao icone="upload" texto="Escolher o arquivo" acao={escolherPfx} secundario />}
      </View>
      <Campo rotulo="Senha do certificado" ajuda="A que a certificadora mandou ou você criou." valor={senha} mudar={setSenha} secreto />
      <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
      <AceiteDoTeste texto={meu?.teste} marcado={aceite} mudar={setAceite} />
      <CaixaDoCertificado marcado={termo} mudar={setTermo} />
      {recado('certificado')}
      <Botao texto={certificado?.renovar ? 'Renovar certificado' : 'Enviar certificado'} acao={enviarCertificado} />
    </>
  );
  const remocao = (
    <>
      <Aviso texto={meu?.aviso ?? ''} tom="aviso" />
      {certificado?.situacao === 'Ativo' && <LinhaLink icone="trash-2" titulo="Remover certificado" sub="Você para de emitir por aqui" acao={() => setConfirmar(CONFIRMAR_REMOCAO)} />}
      {recado('remover')}
      {!!confirmar && (
        <>
          <Aviso texto={confirmar} />
          {/* O primeiro sim ainda pergunta do MDF-e aberto, se houver; a chave apagada não volta. */}
          <Botao secundario texto="Remover mesmo assim" acao={() => remover(confirmar !== CONFIRMAR_REMOCAO)} />
          <Botao secundario texto="Manter o certificado" acao={() => setConfirmar('')} />
        </>
      )}
    </>
  );

  if (ver && !(umaParte ? cadastro : meu)) {
    return (
      <Tela>
        <Voltar href="/eu" texto="Eu" />
        {erro ? <Aviso texto={erro} /> : <Text role="status" style={estilos.ajuda}>Carregando os seus documentos...</Text>}
      </Tela>
    );
  }
  if (ver && !umaParte && meu) {
    return (
      <UmDocumento
        key={`${ver} ${esteAparelho}`}
        ver={ver as Ver}
        emitente={meu.emitente}
        certificado={meu.certificado}
        certificadora={meu.certificadora}
        aparelho={aparelho}
        esteAparelho={esteAparelho}
        verAparelho={verAparelho}
        envio={envio}
        remover={remocao}
        erro={onde ? '' : erro}
        aviso={aviso}
      />
    );
  }

  const deQuem = meu?.emitente ? <Text style={estilos.rotulo}>{`${meu.emitente.razao_social}, CNPJ ${documento(meu.emitente.cnpj ?? '')}`}</Text> : null;
  const placaDoEmitente = (
    <Placa titulo="Dados do emitente">
      {passo ? deQuem : null}
      <Escolha rotulo="Regime tributário" opcoes={REGIME} valor={emitente.regime} mudar={(v) => setEmitente({ ...emitente, regime: v })} />
      <Campo rotulo="Inscrição estadual" valor={emitente.inscricao_estadual} mudar={(v) => setEmitente({ ...emitente, inscricao_estadual: v })} />
      <AvisoDaInscricao uf={emitente.uf} ie={emitente.inscricao_estadual} />
      <RegimeDoSimples dados={emitente} mudar={setEmitente} />
      {numerou ? null : (
        <Escolha rotulo="Você já emitiu CT-e em outro programa?" opcoes={{ Sim: 'Sim', Não: 'Não, este é o primeiro' }} valor={emitiuFora}
          mudar={(v) => (setEmitiuFora(v), v === 'Não' && setEmitente({ ...emitente, ...numeracaoSalva }))} />
      )}
      {numerou || emitiuFora === 'Sim' ? (
        <>
          <Text style={estilos.ajuda}>Informe a série e o último número usado lá: a SEFAZ recusa número repetido.</Text>
          <Campo rotulo="Série do CT-e" valor={emitente.serie_cte} mudar={(v) => setEmitente({ ...emitente, serie_cte: v })} />
          <Campo rotulo="Último número do CT-e" formato="numero" valor={emitente.ultimo_numero_cte} mudar={(v) => setEmitente({ ...emitente, ultimo_numero_cte: v })} />
          <Campo rotulo="Série do MDF-e" valor={emitente.serie_mdfe} mudar={(v) => setEmitente({ ...emitente, serie_mdfe: v })} />
          <Campo rotulo="Último número do MDF-e" formato="numero" valor={emitente.ultimo_numero_mdfe} mudar={(v) => setEmitente({ ...emitente, ultimo_numero_mdfe: v })} />
        </>
      ) : null}
      {camposEndereco}
      {recado('emitente')}
      {passo ? null : <Botao texto="Salvar dados do emitente" acao={() => salvarEmitente()} secundario />}
    </Placa>
  );
  const noPasso = (n: number) => !passo || passo === n;
  // Sem o cadastro não há parte sozinha: a tela inteira leva a ele.
  const so = cadastro?.caminhoneiro ? umaParte : undefined;
  const nfse = fechado && cadastro?.caminhoneiro?.caminho === 'CNTA' ? cadastro.nfse_do_cpf : undefined; // na cidade, se a equipe ligou
  return (
    <Tela estreita>
      <View ref={topo} />
      {volta ? <Voltar href="/nota" texto="Nota" acao={voltarParaANota} /> : <Voltar href="/eu" texto="Eu" />}
      {fechado && !so ? <Chamada titulo={CPF_FECHADO} fala={`${CPF_FECHADO}. Entre cidades, você monta a Nota aqui e emite na Nota Fiscal Fácil, o aplicativo do governo.`} /> : <Titulo>{so ? SO[so] : passo ? 'Seu cadastro' : 'Documentos'}</Titulo>}
      {passo ? (
        <View style={{ gap: 8 }}>
          <LinhaDoTempo deitada passos={PASSOS.map((_, i) => ({ titulo: String(i + 1), estado: i + 1 < passo && (i || certificado) ? 'feito' : i + 1 === passo ? 'agora' : 'depois' }))} />
          <Text role="heading" aria-level={2} style={estilos.rotulo}>{`Passo ${passo} de ${PASSOS.length}: ${PASSOS[passo - 1]}`}</Text>
        </View>
      ) : null}
      {volta ? <Aviso tom="info" texto={volta !== 'corrigir' ? 'Falta isto do seu cadastro. Ao salvar, você volta para a Nota, e a DANFE continua lá.' : 'Corrija, salve e toque em Nota, no alto, para voltar.'} /> : null}
      {recado('')}
      {passo && passo > 2 && cadastro?.aviso_rntrc ? <Aviso texto={cadastro.aviso_rntrc} /> : null}

      {!so && caminho === 'Certificado próprio' && meu && noPasso(1) && (
        <>
          <Placa titulo="Certificado A1">
          {deQuem}
          {!!certificado && (
            <Aviso
              tom={certificado.situacao === 'Ativo' && !certificado.renovar ? 'ok' : 'erro'}
              texto={
                certificado.situacao === 'Ativo'
                  ? `${certificado.tipo} válido até ${br.data(certificado.validade)}${certificado.renovar ? `. Vence em ${certificado.dias_para_vencer} dias: renove para não parar de emitir.` : '.'}`
                  : `Certificado ${certificado.situacao.toLowerCase()}. Para emitir, envie um certificado A1 válido.`
              }
            />
          )}
          {!!certificado && (
            <Link href="/plano" style={[estilos.link, { minHeight: alvo.minimo }]}>
              Plano e pagamento
            </Link>
          )}
          {!!meu.certificadora && (!certificado || certificado.renovar) && (
            <>
              <Pressable role="link" aria-label="Comprar o certificado A1" style={{ minHeight: alvo.minimo, justifyContent: 'center' }} onPress={() => Linking.openURL(meu.certificadora!.url)}>
                <Text style={estilos.link}>Comprar o certificado A1</Text>
              </Pressable>
              <Text style={estilos.ajuda}>{meu.certificadora.instrucao}</Text>
            </>
          )}
          {certificado?.situacao === 'Ativo' && !esteAparelho && (
            <>
              <Aviso texto="Este aparelho só lê." />
              <AparelhoNovo meu={aparelho} aoMudar={verAparelho} />
            </>
          )}
          {(!certificado || certificado.renovar || !esteAparelho) && (
            <>
              {envio}
            </>
          )}
          {remocao}
          </Placa>
          {!!meu.emitente && certificado?.situacao === 'Ativo' && (
            <Placa titulo="Liberação no estado">
              <LiberacaoDoCNPJ uf={emitente.uf} cnpj={documento(meu.emitente.cnpj ?? '')} semTitulo />
            </Placa>
          )}
        </>
      )}

      {passo === 1 ? (
        <>
          <Botao texto="Enviar o certificado depois" acao={() => irPara(2)} secundario />
          <LinhaLink icone="id-card" titulo="Não tenho CNPJ" sub="Voltar e escolher Só tenho CPF" acao={() => setCaminho('')} />
        </>
      ) : null}

      {passo === 2 && meu?.emitente ? placaDoEmitente : null}

      {(!so || so === 'rntrc') && noPasso(2) ? (
      <Placa titulo={passo ? 'Você' : 'Como você emite'}>
      {passo ? null : caminhos.map((c) => (
        <Opcao key={c.caminho} texto={c.titulo} marcada={caminho === c.caminho} aoEscolher={() => setCaminho(c.caminho)}>
          <Text style={estilos.ajuda}>{c.explicacao}</Text>
        </Opcao>
      ))}

      {!!caminho && (
        <>
          <Campo rotulo="Celular" formato="celular" valor={campos.celular} mudar={(v) => setCampos({ ...campos, celular: v })} />
            <>
              <Campo rotulo="Nome" valor={campos.nome} mudar={(v) => setCampos({ ...campos, nome: v })} />
              <Campo rotulo="RNTRC" valor={campos.rntrc} mudar={(v) => setCampos({ ...campos, rntrc: v })} keyboardType="number-pad" />
              {caminho === 'Certificado próprio' && (
                <>
                  {/* Para o CNPJ o RNTRC é o da empresa, com o caminhão vinculado a ela; o app só avisa (#54).
                      Com o RNTRC salvo e conferido na tabela da ANTT, não pergunta. */}
                  {!(rntrcSalvo && cadastro?.rntrc_conferido != null) && (
                    <>
                      {rntrcSalvo && <Text style={estilos.ajuda}>Não conseguimos conferir este RNTRC na tabela da ANTT, que atrasa até cerca de 40 dias.</Text>}
                      <Escolha
                        rotulo="Este RNTRC é o do seu CNPJ?"
                        opcoes={{ Sim: 'Sim, é o da empresa', Não: 'Não, é o do meu CPF' }}
                        valor={campos.rntrc_do_cnpj}
                        mudar={(v) => setCampos({ ...campos, rntrc_do_cnpj: v })}
                      />
                    </>
                  )}
                </>
              )}
              {/* Caminhoneiro com CNPJ: o RNTRC da empresa; autônomo: a tabela da ANTT diz que o RNTRC é de outro (54c). */}
              {!!cadastro?.aviso_rntrc && <Text style={estilos.ajuda}>{cadastro.aviso_rntrc}</Text>}
              <Text style={estilos.ajuda}>Onde você recebe o frete: vai no MDF-e e nas Notas preparadas pelas Empresas, que são avisadas da sua conta.</Text>
              <Campo rotulo="Chave PIX onde recebe o frete" valor={campos.pix} mudar={(v) => setCampos({ ...campos, pix: v })} />
              {/* Chave errada manda o dinheiro para outro: a linha mostra a chave inteira, e só entra com o toque. */}
              {campos.pix ? null : (
                [
                  [campos.celular.replace(/\D/g, '').length === 11 && `+55${campos.celular.replace(/\D/g, '')}`, 'O meu celular é a minha chave PIX'],
                  [cadastro?.aviso_email, 'O meu e-mail é a minha chave PIX'],
                  [meu?.emitente?.cnpj, 'O meu CNPJ é a minha chave PIX'],
                ] as const
              ).map(([chave, sub]) => (chave ? <LinhaLink key={sub} icone="copy" titulo={br.pix(chave)} sub={sub} acao={() => setCampos((atual) => ({ ...atual, pix: chave }))} /> : null))}
              <Recolhido titulo="Não uso PIX" aberto={!!campos.banco}>
                <CampoBanco rotulo="Banco (nome ou número)" valor={campos.banco} mudar={(v) => setCampos((atual) => ({ ...atual, banco: v }))} />
                <Campo rotulo="Agência" valor={campos.agencia} mudar={(v) => setCampos({ ...campos, agencia: v })} keyboardType="number-pad" />
              </Recolhido>
              <Recolhido titulo="Vim por uma associação ou sindicato" aberto={!!campos.entidade_origem || !!convite}>
              <Escolha rotulo="Entidade de origem" opcoes={{ ...Object.fromEntries(entidades.map((e) => [e, e])), '': 'Nenhuma' }} valor={campos.entidade_origem ?? ''} mudar={escolherEntidade} />
              {entidadeNova && <AutorizarEntidade entidade={campos.entidade_origem} marcada={autoriza} mudar={setAutoriza} />}
              </Recolhido>
            </>
          {recado('cadastro')}
          <Botao texto={passo ? 'Salvar e continuar' : 'Salvar cadastro'} acao={salvar} secundario={!passo && certificadoPendente} />
        </>
      )}
      </Placa>
      ) : null}

      {so ? null : <SuspensaoDoEmitente />}

      {so || !noPasso(1) ? null : <CertificadoDoParceiro aoConfirmar={aplicarCertificado} />}

      {!so && cadastro?.caminhoneiro?.caminho === 'CNTA' && cadastro.cnta_ativa && (
        <>
          <VinculoPAA aoEnviar={() => chamar('rota.nucleo.certificado.meu_certificado').then(aplicarCertificado)} />
          {!!meu?.emitente && !meu.emitente.cnpj && (
            <Placa titulo="Dados do emitente">
              {camposEndereco}
              <OpcaoDoAutonomo dados={emitente} mudar={setEmitente} />
              {recado('emitente')}
              <Botao texto="Salvar dados do emitente" acao={() => salvarEmitente()} secundario />
            </Placa>
          )}
        </>
      )}

      {!so && !passo && caminho === 'Certificado próprio' && meu?.emitente ? placaDoEmitente : null}

      {fechado && !so && (
        <>
          {cadastro?.caminhoneiro?.caminho === 'CNTA' && (
            <Placa>
              <Selo texto="Contato guardado" tom="ok" />
              <AvisoPorEmail email={cadastro.aviso_email ?? ''} aoMudar={setCadastro} />
            </Placa>
          )}
          <Placa titulo="O que dá para fazer hoje">
            <Text style={estilos.rotulo}>Frete entre cidades</Text>
            <Text style={estilos.ajuda}>Você monta a Nota aqui, copia os dados para a Nota Fiscal Fácil, o aplicativo do governo, e emite lá o CT-e e o MDF-e. Precisa do RNTRC ativo, da conta gov.br e de internet. O seu estado pode pedir liberação antes.</Text>
            <LinhaLink icone="plus" tom="ok" titulo="Criar nota" href="/nota" />
            <Text style={estilos.rotulo}>Frete dentro da cidade</Text>
            <Text style={estilos.ajuda}>{nfse ? 'A NFS-e sai por aqui, se a prefeitura cadastrou o seu CPF e liberou o CPF no Emissor Nacional.' : 'A NFS-e ainda não sai por este app. Pergunte na prefeitura como emitir com o seu CPF.'}</Text>
            <LinhaLink icone="id-card" titulo="Emitir com CNPJ, se você tiver" sub="Com o certificado A1 do CNPJ. Vale para o MEI" acao={() => setCaminho('Certificado próprio')} />
          </Placa>
          {nfse ? (
            <Placa titulo="NFS-e na sua cidade">
              {nfse === 'certificado' ? (
                <>
                  <Text style={estilos.ajuda}>O certificado de CPF (e-CPF A1) assina só a NFS-e. Ele não vale para o frete entre cidades.</Text>
                  {envio}
                  {remocao}
                </>
              ) : esteAparelho ? null : (
                <AparelhoNovo meu={aparelho} aoMudar={verAparelho} />
              )}
              <Campo rotulo="Inscrição municipal" ajuda="É o número do seu cadastro de autônomo na prefeitura." valor={emitente.inscricao_municipal} mudar={(v) => setEmitente({ ...emitente, inscricao_municipal: v })} />
              {camposEndereco}
              {recado('nfse')}
              <Botao texto="Salvar os dados da NFS-e" acao={() => salvarEmitente('nfse')} secundario />
            </Placa>
          ) : null}
          <Placa titulo="Quando a CNTA abrir, vai pedir">
            <Lembretes itens={['A sua conta gov.br, para autorizar quem emite por você', 'O seu CPF e o seu RNTRC', 'A placa do caminhão']} />
          </Placa>
        </>
      )}
      {!!cadastro?.caminhoneiro && (
        <>
          {(!so || so === 'caminhao') && noPasso(3) ? (
          <Placa titulo="Veículos">
          {cadastro.veiculos.map((v) => (
            <View key={v.name} style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 8 }}>
              <Text style={[estilos.rotulo, { flex: 1, marginBottom: 0 }]}>{`${v.tipo} ${br.placa(v.placa)}, tara ${br.peso(v.tara)}`}</Text>
              <Pressable role="button" aria-label={`Remover ${br.placa(v.placa)}`} style={{ minHeight: alvo.minimo, minWidth: alvo.minimo, justifyContent: 'center' }} onPress={() => agir(() => chamar('rota.nucleo.cadastro.remover_veiculo', { nome: v.name }), 'Veículo removido.', 'veiculo')}>
                <Text style={estilos.link}>Remover</Text>
              </Pressable>
            </View>
          ))}
          <Opcao texto="Tração" marcada={veiculo.tipo === 'Tração'} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Tração' })} />
          <Opcao texto="Reboque" marcada={veiculo.tipo === 'Reboque'} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Reboque' })} />
          <Campo rotulo="Placa" formato="placa" valor={veiculo.placa} mudar={(v) => setVeiculo({ ...veiculo, placa: v })} />
          <Campo rotulo={`Peso do ${veiculo.tipo === 'Reboque' ? 'reboque' : 'caminhão'} vazio (tara), em kg`} formato="numero" valor={veiculo.tara} mudar={(v) => setVeiculo({ ...veiculo, tara: v })} />
          {(veiculo.tipo === 'Reboque' || (veiculo.tp_rod && veiculo.tp_rod !== '03')) && <Campo rotulo="Capacidade (kg)" formato="numero" valor={veiculo.cap_kg} mudar={(v) => setVeiculo({ ...veiculo, cap_kg: v })} />}
          <Campo rotulo="Número de eixos (para o Frete)" valor={veiculo.eixos} mudar={(v) => setVeiculo({ ...veiculo, eixos: v })} keyboardType="number-pad" />
          <CampoEstado rotulo="Estado da placa" valor={ufDaPlaca} mudar={(uf) => setVeiculo({ ...veiculo, uf })} />
          <TiposDoVeiculo veiculo={veiculo} mudar={setVeiculo} />
          {veiculo.tipo === 'Reboque' && temCaminhao && !temReboque ? <Text style={estilos.ajuda}>O cavalo mecânico só emite com um reboque.</Text> : null}
          {recado('veiculo')}
          <Botao texto="Salvar veículo" acao={incluir} secundario={!passo || temCaminhao} />
          {passo && temCaminhao ? <Botao texto="Continuar" acao={() => irPara(4)} /> : null}
          </Placa>
          ) : null}

          {/* A apólice própria entra em cada Nota em que o seguro é seu (#85). */}
          {(!so || so === 'seguro') && noPasso(4) ? (
          <Placa titulo={so ? 'A sua apólice' : 'Seguro da carga'}>
          <Text style={estilos.ajuda}>Se você tem apólice própria, guarde aqui: ela entra sozinha em cada nota em que o seguro é seu. A averbação é por viagem e vai na nota.</Text>
          <CampoSeguradora valor={apolice} mudar={(novo) => setApolice((atual) => ({ ...atual, ...novo(atual) }))} />
          <Campo rotulo="Número da apólice" valor={apolice.apolice} mudar={(v) => setApolice({ ...apolice, apolice: v })} />
          {recado('apolice')}
          <Botao texto="Salvar apólice" acao={() => agir(() => chamar('rota.nucleo.cadastro.salvar_apolice', apolice), 'Apólice salva.', 'apolice')} secundario />
          {passo ? <Botao texto={cadastro.apolice ? 'Terminar' : 'Não tenho apólice, terminar'} acao={() => (globalThis.localStorage?.removeItem(CADASTRO_ABERTO), router.replace('/inicio'))} /> : null}
          {!!cadastro.apolice && (
            <Botao
              texto="Remover apólice"
              acao={() => agir(async () => (setApolice({ seguradora: '', seguradora_cnpj: '', apolice: '' }), chamar('rota.nucleo.cadastro.remover_apolice')), 'Apólice removida.', 'apolice')}
              secundario
            />
          )}
          </Placa>
          ) : null}
        </>
      )}
    </Tela>
  );
}

// Só com CPF: para onde vai o aviso de abertura; sem trocar, é o e-mail do login.
function AvisoPorEmail({ email, aoMudar }: { email: string; aoMudar: (c: Cadastro) => void }) {
  const [novo, setNovo] = useState<string>();
  const [erro, setErro] = useState('');
  const guardar = () =>
    chamar('rota.nucleo.cadastro.mudar_aviso_email', { email: novo }).then((c) => (aoMudar(c), setNovo(undefined), setErro('')), (x) => setErro(porque(x)));
  return (
    <>
      <Texto>{email ? `Vamos escrever para ${email} quando abrir. Ainda não temos data.` : 'Avisamos você quando abrir. Ainda não temos data.'}</Texto>
      {novo === undefined ? (
        <Botao secundario texto="Trocar o e-mail" acao={() => setNovo(email)} />
      ) : (
        <>
          <Campo rotulo="Seu e-mail" valor={novo} mudar={setNovo} erro={erro} keyboardType="email-address" autoComplete="email" />
          <Botao secundario texto="Guardar o e-mail" acao={guardar} />
        </>
      )}
    </>
  );
}
