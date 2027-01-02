import { Link, useLocalSearchParams, useRouter } from 'expo-router';
import { Fragment, useEffect, useRef, useState, type ComponentRef, type ReactNode } from 'react';
import { Linking, Pressable, Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { escolherArquivo } from '../arquivo';
import { AvisoDaInscricao, CAMPOS_SIMPLES, doSimples, EscolhaQueRecolhe, OpcaoDoAutonomo, REGIME, RegimeDoSimples, semZero, SIMPLES, TiposDoVeiculo, comFrete, levaCarga } from '../cadastro';
import { CampoEstado } from '../cidade';
import { ComPergunta } from '../com-pergunta';
import { CampoInscricao, CampoPreenchido, CampoRntrc, FotoDoCaminhao, MandarAoContador } from '../confira';
import { Chegou, OssoCampos, OssoDados, OssoLinhas, OssoSelo, OssoTitulo, Osso, Bloco, TelaCarregando } from '../carregando';
import { Botao, Campo, Escolha, estilos, Opcao } from '../componentes';
import { AutorizarEntidade, doConvite } from '../entidade';
import { emNumero } from '../dinheiro';
import { mudarMarca } from '../marca';
import { alvo } from '../tema';
import { LiberacaoDoCNPJ } from '../liberacao';
import { CampoSeguradora } from '../lista-oficial';
import { CamposDoEndereco, ENDERECO_CHAVES } from '../endereco';
import { completar } from '../preencher';
import { cadastroMudou, faltaNoCadastro, lerProntidao, type Prontidao } from '../para-emitir';
import { CertificadoDoParceiro } from '../parceiros';
import { SuspensaoDoEmitente } from '../suspensao';
import { Aviso, Chamada, Coluna, documento, Duas, LinhaDoTempo, LinhaLink, Placa, Recolhido, Tela, Titulo, Voltar } from '../pecas';
import { AparelhoNovo, CampoPin, MeuAparelho } from '../pin';
import { CampoPix } from '../pix';
import { irParaAEmpresa } from '../tenho-motoristas';
import { UmDocumento, type Ver } from '../um-documento';
import { VinculoPAA } from '../vinculo';
import { porque } from '../mensagem';
import { ACEITE_DO_A1, AceiteDoTeste, CaixaDoCertificado } from '../termos';
import * as br from '../formatos';

const CONFIRMAR_REMOCAO = 'Remover o certificado? A chave é apagada na hora e não volta. Para emitir de novo, você envia o arquivo outra vez.';

type Cadastro = {
  caminhoneiro: null | { name?: string; nome?: string; celular?: string; rntrc?: string; rntrc_do_cnpj?: string; pix?: string; banco?: string; agencia?: string; caminho?: string; entidade_origem?: string; aviso_cnta?: number };
  da_empresa?: boolean; // emite por uma Empresa: o cadastro é o dela
  veiculos: { name: string; tipo: string; placa: string; tara: number; tp_rod?: string | null }[];
  apolice: null | { seguradora: string; seguradora_cnpj: string; apolice: string };
  cnta_ativa: boolean;
  nfse_do_cpf?: 'certificado' | 'procuração' | null; // como a NFS-e de quem só tem CPF sai com a CNTA fechada
  aviso_email?: string; // o e-mail do login, para usar como chave PIX
  aviso_rntrc?: string | null; // Caminhoneiro com CNPJ: o RNTRC tem de ser o da empresa (#54); autônomo: o RNTRC é de outro (54c)
  rntrc_conferido?: boolean | null; // pela Tabela do RNTRC da ANTT; null: não deu para conferir
};
type Caminho = { caminho: string; titulo: string; explicacao: string; aberto: boolean };
const NUMERACAO = ['serie_cte', 'ultimo_numero_cte', 'serie_mdfe', 'ultimo_numero_mdfe'] as const;
/** O que o servidor guarda do Emitente, em texto, como os campos da tela usam. */
const doEmitente = (e: Emitente) =>
  semZero(Object.fromEntries(['regime', 'inscricao_estadual', ...CAMPOS_SIMPLES, ...NUMERACAO, ...ENDERECO_CHAVES].map((c) => [c, String(e[c as keyof Emitente] ?? '')])));
const completo = (dados: Record<string, string>) => ENDERECO_CHAVES.every((c) => c === 'complemento' || dados[c]);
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
  responsavel?: string | null; // o nome que está no certificado
  rntrc?: string | null; // o do CNPJ, na tabela da ANTT
  inscricoes?: string[]; // as ativas que a busca achou no estado
  decidindo?: boolean; // a Receita ainda não disse se o CNPJ é de MEI ou de Empresa
  buscando?: boolean; // a busca da inscrição ainda não terminou
};

// As partes que o menu do computador abre sozinhas, com o título de cada tela.
const SO = { caminhao: 'Caminhão', rntrc: 'RNTRC', seguro: 'Seguro da carga', emitente: 'Seu cadastro' };
// O primeiro cadastro de quem tem CNPJ, uma parte por vez. Depois de salvo, a tela mostra tudo junto. O seguro fica para a
// primeira viagem que pedir.
const PASSOS = ['Certificado', 'Confira os seus dados', 'Caminhão'];
// O MEI leva o CPF ou a raiz do CNPJ na razão social: tirados os números, sobra o nome da pessoa. Nome de empresa não serve.
const nomeNoMei = (razao: string) => (/^[\d.]{8,10}\s|\s\d{11}$/.test(razao) ? razao.replace(/^[\d.]+\s+|\s+\d{11}$/g, '') : '');
const CADASTRO_ABERTO = 'cadastro-aberto'; // no localStorage: de quem é o cadastro guiado que ainda não terminou
const CPF_FECHADO = 'Só com CPF: dá para emitir hoje';

/** Com o certificado em dia, falta o regime, a inscrição estadual ou o endereço (o certificado de outro CNPJ começa sem eles). */
const faltaEmitente = (posso?: Prontidao) =>
  posso?.caminho === 'Certificado próprio' && !posso.da_empresa && posso.falta.includes('emitente') && !posso.falta.includes('certificado');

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
  const [naMao, setNaMao] = useState<string[]>([]); // o que faltava e a pessoa começou a preencher: fica no grupo de cima
  const [daReceita, setDaReceita] = useState<Record<string, string>>({});
  const [voltasDaConta, setVoltasDaConta] = useState(0); // quantas vezes a tela já perguntou se o CNPJ é de MEI ou de Empresa
  const [voltas, setVoltas] = useState(0); // quantas vezes a tela já perguntou se a inscrição chegou
  const [fotografar, setFotografar] = useState(true); // o caminhão começa pela foto do documento
  const [aviso, setAviso] = useState('');
  const [onde, setOnde] = useState(''); // junto de qual botão; vazio: no topo
  const [meu, setMeu] = useState<MeuCertificado>();
  const [aceite, setAceite] = useState(false);
  const [termo, setTermo] = useState(false);
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [emitente, setEmitente] = useState<Record<string, string>>({});
  const [enderecoPronto, setEnderecoPronto] = useState(false); // veio inteiro do cadastro: fica recolhido, e não se fecha enquanto a pessoa digita
  const [confirmar, setConfirmar] = useState('');
  const [erro, setErro] = useState('');
  const [pediu, setPediu] = useState(false); // a primeira busca acabou, com ou sem resposta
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
      setCampos((atual) => ({
        nome: c.nome || atual.nome, celular: c.celular ?? '', rntrc: c.rntrc || atual.rntrc, rntrc_do_cnpj: c.rntrc_do_cnpj ?? '', entidade_origem: c.entidade_origem ?? '',
        pix: c.pix ?? '', banco: c.banco ?? '', agencia: c.agencia ?? '',
      }));
    }
  }

  async function aplicarCertificado(novo: MeuCertificado) {
    setMeu(novo);
    mudarMarca(novo.marca);
    await verAparelho(await chamar('rota.nucleo.aparelho.meu_aparelho'));
    const e = novo.emitente;
    if (!e) return;
    const carregado = doEmitente(e);
    setEmitente(carregado);
    setEnderecoPronto(completo(carregado));
    if (e.cnpj) {
      setCaminho((atual) => atual || 'Certificado próprio'); // saiu depois do certificado: volta no passo seguinte, sem perguntar de novo
      setCampos((atual) => ({ ...atual, nome: atual.nome || novo.responsavel || nomeNoMei(e.razao_social), rntrc: atual.rntrc || novo.rntrc || '' }));
    }
    // Sem endereço ainda: o do cadastro do CNPJ na Receita entra, com o regime, para a pessoa conferir.
    if (e.cnpj && !e.logradouro) {
      const achou = await completar('cnpj', e.cnpj, [...ENDERECO_CHAVES, 'regime'], 'cnpj');
      if (achou) setEmitente(achou.campos);
      if (achou) setEnderecoPronto(completo(achou.campos(carregado)));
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
      if (ok) cadastroMudou();
      return true;
    } catch (e) {
      // A Receita respondeu no meio do cadastro, e a conta virou Empresa: segue nela, sem mostrar a recusa.
      if (!ver && cadastro && !cadastro.da_empresa && (await irParaAEmpresa().catch(() => false))) return false;
      setErro(porque(e));
      return false;
    }
  }

  useEffect(() => {
    agir(async () => {
      setCaminhos(await chamar('rota.nucleo.cadastro.caminhos'));
      setEntidades(await chamar('rota.nucleo.cadastro.listar_entidades'));
      const doCertificado: MeuCertificado = await chamar('rota.nucleo.certificado.meu_certificado');
      await aplicarCertificado(doCertificado);
      const novo: Cadastro = await chamar('rota.nucleo.cadastro.meu_cadastro');
      // Da Nota, fora do cadastro guiado: abre só nos dados do emitente, se é o que falta.
      const guiado = globalThis.localStorage?.getItem(CADASTRO_ABERTO) === novo.caminhoneiro?.name;
      if (volta === '1' && !ver && novo.caminhoneiro && !guiado && faltaEmitente(await lerProntidao().catch(() => undefined))) router.setParams({ ver: 'emitente' });
      // Sem o cadastro ou sem o CNPJ, esse bloco não existe sozinho: vale a tela inteira, ou os 4 passos no primeiro acesso.
      if (ver === 'emitente' && !(novo.caminhoneiro?.caminho === 'Certificado próprio' && doCertificado.emitente)) router.setParams({ ver: undefined });
      if (novo.da_empresa && !ver) await irParaAEmpresa();
      aplicar(novo);
      const convidou = await doConvite(convite);
      if (convidou) escolherEntidade(convidou);
    }).then(() => setPediu(true));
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

  const fechado = caminho === 'CNTA' && !cadastro?.cnta_ativa;
  const rntrcSalvo = !!cadastro?.caminhoneiro?.rntrc && campos.rntrc === cadastro.caminhoneiro.rntrc; // a conferência é do RNTRC salvo
  // Quem parou no meio volta ao passo em que estava.
  const quem = cadastro?.caminhoneiro?.name;
  const tracao = cadastro?.veiculos?.find((v) => v.tipo === 'Tração');
  const faltaVeiculo = !tracao || (tracao.tp_rod === '03' && !cadastro?.veiculos?.some((v) => v.tipo === 'Reboque'));
  const emAberto = !!quem && globalThis.localStorage?.getItem(CADASTRO_ABERTO) === quem;
  // Da Nota sem `ver`, o caminhão e o RNTRC já estão lá: o que falta é o certificado ou os dados do emitente.
  const parado = !emAberto ? undefined : volta ? (meu?.certificado?.situacao === 'Ativo' ? 2 : 1) : faltaVeiculo ? 3 : undefined;
  const passo = !ver && caminho === 'Certificado próprio' && meu && cadastro
    ? passoAberto ?? (cadastro.caminhoneiro ? parado : meu.certificado?.situacao === 'Ativo' ? 2 : 1)
    : undefined;
  const cnpj = meu?.emitente?.cnpj;
  useEffect(() => {
    if (passo === 2 && cnpj) completar('cnpj', cnpj, ['regime'], 'cnpj').then((achou) => achou && setDaReceita(achou.campos({})), () => undefined);
  }, [passo, cnpj]);
  // A busca da inscrição corre no servidor: a tela espera uns segundos por ela, e só o campo vazio recebe a resposta.
  const buscando = Boolean(meu?.buscando && !emitente.inscricao_estadual && voltas < 5);
  useEffect(() => {
    if (passo !== 2 || !buscando) return;
    const espera = setTimeout(async () => {
      const novo: MeuCertificado | undefined = await chamar('rota.nucleo.certificado.meu_certificado').catch(() => undefined);
      setVoltas((v) => v + 1);
      if (!novo?.emitente) return;
      const chegou = doEmitente(novo.emitente);
      setMeu(novo);
      setEmitente((atual) => ({ ...chegou, ...Object.fromEntries(Object.entries(atual).filter(([, v]) => v)) }));
    }, 2000);
    return () => clearTimeout(espera);
  }, [passo, buscando, voltas]);
  // O CNPJ decide a conta: o de MEI segue aqui, e os outros já nascem Empresa. Sem resposta a tempo, segue como MEI.
  const esperando = Boolean(!cpf && meu?.decidindo && meu.certificado?.situacao === 'Ativo' && cadastro && !cadastro.caminhoneiro && !cadastro.da_empresa);
  useEffect(() => {
    if (!esperando) return;
    const espera = setTimeout(async () => {
      const novo: MeuCertificado | undefined = await chamar('rota.nucleo.certificado.meu_certificado').catch(() => undefined);
      const decidiu = novo && !novo.decidindo;
      if (!decidiu && voltasDaConta < 20) return setVoltasDaConta((v) => v + 1);
      if (decidiu && (await irParaAEmpresa().catch(() => false))) return;
      if (ver) router.setParams({ ver: undefined });
      irPara(2);
      await aplicarCertificado({ ...(novo ?? meu!), decidindo: false });
    }, 2000);
    return () => clearTimeout(espera);
  }, [esperando, voltasDaConta]);
  // Sem o cadastro não há parte sozinha: a tela inteira leva a ele.
  const so = cadastro?.caminhoneiro ? umaParte : undefined;
  const topo = useRef<ComponentRef<typeof View>>(null);
  const irPara = (n: number) => {
    setPassoAberto(n);
    setOnde('');
    (topo.current as unknown as HTMLElement | null)?.scrollIntoView?.(); // cada passo começa do alto
  };
  // Veio da Nota nova: pede o que ainda falta e volta para ela, que ficou aberta por baixo.
  const voltarParaANota = () => (router.canGoBack() ? router.back() : router.replace('/nota'));
  const seguirParaANota = async () => {
    const posso = await lerProntidao().catch(() => undefined);
    const falta = faltaNoCadastro(posso)?.ver ?? (!passo && faltaEmitente(posso) ? 'emitente' : undefined);
    if (!falta) return voltarParaANota();
    if (falta === 'emitente' && ver === falta) return setAviso('Salvo, mas ainda falta o regime, a inscrição estadual ou o endereço.'); // junto do botão
    setAviso('');
    router.setParams({ ver: falta });
    irPara(1);
  };
  const salvar = async () => {
    const guardou = await agir(
      async () => {
        // Com os dados do emitente na mesma tela, sair para a Nota perderia o que foi digitado neles.
        if ((passo || (volta && !so && caminho === 'Certificado próprio')) && meu?.emitente) await gravarEmitente();
        await chamar('rota.nucleo.cadastro.salvar_caminhoneiro', {
          caminho, ...campos, entidade_aceite: entidadeNova && autoriza ? 1 : 0,
          ...(fechado && entidadeNova ? { entidade_origem: undefined } : {}), // com o caminho fechado a tela não mostra a escolha
        });
        const novo: Cadastro = await chamar('rota.nucleo.cadastro.meu_cadastro');
        if (passo && novo.caminhoneiro?.name) globalThis.localStorage?.setItem(CADASTRO_ABERTO, novo.caminhoneiro.name);
        return novo;
      },
      'Cadastro salvo.',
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
  const aoConfirmarDoParceiro = async (novo: MeuCertificado) => {
    await aplicarCertificado(novo);
    const { caminhoneiro }: Cadastro = await chamar('rota.nucleo.cadastro.meu_cadastro');
    setCaminho(caminhoneiro?.caminho || 'Certificado próprio'); // quem só tinha CPF passou ao CNPJ no servidor
    cadastroMudou();
  };
  // A mesma porta para os dois caminhos: do autônomo o servidor só aceita o endereço.
  // Só vai o que mudou nesta tela: o que a busca gravou no servidor nesse meio tempo não volta a ficar vazio.
  const gravarEmitente = async () => {
    const antes = meu?.emitente ? doEmitente(meu.emitente) : {};
    const mudou = (c: string) => (emitente[c] ?? '') !== (antes[c] ?? '');
    const dados = { ...emitente, ...Object.fromEntries(NUMERACAO.map((c) => [c, emNumero(emitente[c])])), ...doSimples(emitente) };
    const novos = Object.entries(dados).filter(([c]) => mudou(c));
    if (novos.length) await aplicarCertificado(await chamar('rota.nucleo.certificado.salvar_emitente', Object.fromEntries(novos)));
  };
  const salvarEmitente = (de = 'emitente') => agir(gravarEmitente, 'Dados do emitente salvos.', de);
  const salvarDadosDoEmitente = async () => {
    // Na página inteira fica: sair perderia o que foi digitado no cadastro, no alto.
    if ((await salvarEmitente()) && volta === '1' && so) await seguirParaANota();
  };
  const camposEndereco = <CamposDoEndereco valor={emitente} mudar={setEmitente} />;
  const remover = (confirmado: boolean) =>
    agir(async () => {
      const resposta = await chamar('rota.nucleo.certificado.remover', { confirmar: confirmado ? 1 : 0 });
      setConfirmar(resposta.confirmar ?? '');
      if (resposta.confirmar) return;
      await aplicarCertificado(resposta);
      cadastroMudou();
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
  // Com a apólice digitada e ainda não guardada, o principal é Salvar: terminar jogaria fora o que a pessoa escreveu.
  const digitouApolice = !!(apolice.seguradora || apolice.seguradora_cnpj || apolice.apolice) && (!cadastro?.apolice || (['seguradora', 'seguradora_cnpj', 'apolice'] as const).some((c) => apolice[c] !== (cadastro.apolice?.[c] ?? '')));
  const terminar = () => (globalThis.localStorage?.removeItem(CADASTRO_ABERTO), router.replace('/inicio'));
  const incluir = async () => {
    const cavalo = veiculo.tipo === 'Tração' && veiculo.tp_rod === '03' && !temReboque;
    const guardou = await agir(() => chamar('rota.nucleo.cadastro.salvar_veiculo', { ...veiculo, uf: ufDaPlaca, tara: emNumero(veiculo.tara), cap_kg: emNumero(veiculo.cap_kg) || null, eixos: emNumero(veiculo.eixos) || null }), 'Veículo salvo.', 'veiculo');
    if (!guardou) return;
    setVeiculo({ tipo: cavalo ? 'Reboque' : 'Tração' }); // o cavalo não emite sem o reboque: ele é o próximo
    if (volta && !cavalo) return seguirParaANota();
    if (passo && !cavalo) return terminar();
    setFotografar(true);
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

  if (!pediu && !erro && !(ver && !umaParte ? meu && aparelho : cadastro)) {
    const alto = volta ? <Voltar href="/nota" texto="Nota" acao={voltarParaANota} /> : <Voltar href="/eu" texto="Eu" />;
    // Sem o endereço, a primeira busca passa pela Receita, que demora: aqui a frase explica.
    if (!ver && meu?.emitente?.cnpj && !meu.emitente.logradouro)
      return <Tela estreita>{alto}<Titulo>Seu cadastro</Titulo><Text role="status" style={estilos.ajuda}>Buscando os dados do seu CNPJ na Receita...</Text></Tela>;
    if (!ver || umaParte)
      return (
        <TelaCarregando estreita oque="Buscando os seus documentos" topo={<>{alto}{umaParte ? <Titulo>{SO[umaParte]}</Titulo> : null}</>}>
          {umaParte ? null : <OssoTitulo />}
          <Placa><Osso l="52%" a={30} /><OssoCampos n={4} /><Bloco /></Placa>
        </TelaCarregando>
      );
    // Os títulos do aparelho e do estado são frases, e ocupam duas linhas no celular.
    return (
      <TelaCarregando oque="Buscando os seus documentos" topo={alto}>
        <OssoTitulo linhas={ver === 'certificado' ? 1 : 2} />
        {ver === 'estado' ? null : <Osso l="74%" />}
        <Duas>
          <Coluna><Placa><OssoSelo /><OssoDados n={3} /><Bloco /></Placa></Coluna>
          <Coluna estreita><Placa><Osso l="62%" a={30} /><OssoLinhas n={2} /></Placa></Coluna>
        </Duas>
      </TelaCarregando>
    );
  }
  if (ver && !(umaParte ? cadastro : meu)) {
    return (
      <Tela>
        <Voltar href="/eu" texto="Eu" />
        <Aviso texto={erro} />
      </Tela>
    );
  }
  if (esperando) {
    return (
      <Tela estreita>
        <Voltar href="/inicio" texto="Início" />
        <Titulo>Seu cadastro</Titulo>
        <Aviso tom="ok" texto="Certificado conferido e guardado." />
        <Text role="status" style={estilos.ajuda}>Buscando os dados do seu CNPJ na Receita...</Text>
      </Tela>
    );
  }
  if (ver && !umaParte && meu) {
    return (
      <Chegou key={`${ver} ${esteAparelho}`}><UmDocumento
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
      /></Chegou>
    );
  }

  // Cada parte do cadastro, uma vez só: no passo 2 elas se dividem entre o que faltou e o que é só conferir.
  const marcar = (c: string, estava?: string) => estava || setNaMao((atual) => (atual.includes(c) ? atual : [...atual, c]));
  const mudarCampo = (c: keyof typeof campos, v: string) => (marcar(c, campos[c]), setCampos((atual) => ({ ...atual, [c]: v })));
  const mudarEmitente = (c: string, v: string) => (marcar(c, emitente[c]), setEmitente((atual) => ({ ...atual, [c]: v })));
  const mudarEndereco = (novo: (atual: Record<string, string>) => Record<string, string>) => (marcar('endereco', completo(emitente) ? 'sim' : ''), setEmitente(novo));
  const pecas: Record<string, ReactNode> = {
    celular: <CampoPreenchido rotulo="Celular" formato="celular" valor={campos.celular} mudar={(v) => mudarCampo('celular', v)} />,
    nome: <CampoPreenchido rotulo="Nome" valor={campos.nome} mudar={(v) => mudarCampo('nome', v)} />,
    rntrc: (
      <>
        <CampoRntrc valor={campos.rntrc} mudar={(v) => mudarCampo('rntrc', v)} conferir={caminho === 'Certificado próprio' && certificado?.situacao === 'Ativo'} />
        {/* Caminhoneiro com CNPJ: o RNTRC da empresa; autônomo: a tabela da ANTT diz que o RNTRC é de outro (54c). */}
        {rntrcSalvo && !!cadastro?.aviso_rntrc && <Text style={estilos.ajuda}>{cadastro.aviso_rntrc}</Text>}
      </>
    ),
    inscricao: (
      <>
        <CampoInscricao valor={emitente.inscricao_estadual ?? ''} mudar={(v) => mudarEmitente('inscricao_estadual', v)} opcoes={meu?.inscricoes} buscando={buscando} />
        <AvisoDaInscricao uf={emitente.uf} ie={emitente.inscricao_estadual} />
      </>
    ),
    pix: (
      <>
      <Text style={estilos.ajuda}>Onde você recebe o frete: vai no MDF-e e nas Notas preparadas pelas Empresas, que são avisadas da sua conta.</Text>
      <CampoPix
        valor={campos}
        mudar={(c, v) => (c === 'pix' ? mudarCampo('pix', v) : setCampos((atual) => ({ ...atual, [c]: v })))}
        prontas={[
          [meu?.emitente?.cnpj, 'O meu CNPJ é a minha chave PIX'],
          [campos.celular.replace(/\D/g, '').length === 11 && `+55${campos.celular.replace(/\D/g, '')}`, 'O meu celular é a minha chave PIX'],
          [cadastro?.aviso_email, 'O meu e-mail é a minha chave PIX'],
        ]}
      />
      </>
    ),
    regime: <EscolhaQueRecolhe rotulo="Regime da empresa" opcoes={REGIME} valor={emitente.regime} fonte={emitente.regime && daReceita.regime === emitente.regime ? 'segundo a Receita' : undefined} mudar={(v) => mudarEmitente('regime', v)} />,
    endereco: enderecoPronto ? (
      <Recolhido titulo={`Endereço: ${emitente.logradouro}, ${emitente.numero}, ${emitente.municipio} (${emitente.uf})`}>{camposEndereco}</Recolhido>
    ) : <CamposDoEndereco valor={emitente} mudar={mudarEndereco} conferir />,
  };
  const faltou = [
    ['celular', campos.celular], ['nome', campos.nome], ['rntrc', campos.rntrc], ['inscricao', emitente.inscricao_estadual, 'inscricao_estadual'],
    ['pix', campos.pix || campos.banco], ['regime', emitente.regime], ['endereco', completo(emitente)],
  ].filter(([c, tem, campo]) => !tem || naMao.includes(String(campo ?? c))).map(([c]) => String(c));
  const conferidas = Object.keys(pecas).filter((c) => !faltou.includes(c));
  const deQuem = meu?.emitente ? <Text style={estilos.rotulo}>{`${meu.emitente.razao_social}, CNPJ ${documento(meu.emitente.cnpj ?? '')}`}</Text> : null;
  const placaDoEmitente = (
    <Placa titulo="Dados do emitente">
      {so ? deQuem : null}
      {pecas.regime}
      {emitente.regime === '4' ? <RegimeDoSimples dados={emitente} mudar={setEmitente} /> : null}
      {pecas.inscricao}
      {pecas.endereco}
      {meu?.emitente?.cnpj ? (
        <Recolhido titulo="Números do contador" aberto={so === 'emitente' && volta === 'corrigir'}>
          {emitente.regime === '4' ? null : <RegimeDoSimples dados={emitente} mudar={setEmitente} />}
          {['1', '2'].includes(emitente.regime) ? <MandarAoContador /> : null}
          <Text style={estilos.ajuda}>O app numera as suas notas sozinho, numa série só dele. Só mude com o seu contador: a SEFAZ recusa número repetido.</Text>
          <Campo rotulo="Série do CT-e" valor={emitente.serie_cte} mudar={(v) => setEmitente({ ...emitente, serie_cte: v })} />
          <Campo rotulo="Último número do CT-e" formato="numero" valor={emitente.ultimo_numero_cte} mudar={(v) => setEmitente({ ...emitente, ultimo_numero_cte: v })} />
          <Campo rotulo="Série do MDF-e" valor={emitente.serie_mdfe} mudar={(v) => setEmitente({ ...emitente, serie_mdfe: v })} />
          <Campo rotulo="Último número do MDF-e" formato="numero" valor={emitente.ultimo_numero_mdfe} mudar={(v) => setEmitente({ ...emitente, ultimo_numero_mdfe: v })} />
        </Recolhido>
      ) : null}
      {recado('emitente')}
      <Botao texto="Salvar dados do emitente" acao={salvarDadosDoEmitente} secundario={!so} />
    </Placa>
  );
  const noPasso = (n: number) => !passo || passo === n;
  const nfse = fechado && cadastro?.caminhoneiro?.caminho === 'CNTA' ? cadastro.nfse_do_cpf : undefined; // na cidade, se a equipe ligou
  return (
    <Chegou><Tela estreita>
      <View ref={topo} style={{ position: 'absolute', top: 0 }} />
      {volta ? <Voltar href="/nota" texto="Nota" acao={voltarParaANota} /> : passo ? <Voltar href="/inicio" texto="Início" /> : <Voltar href="/eu" texto="Eu" />}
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
              <Aviso tom="aviso" texto="Este aparelho só lê." />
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

      {passo === 2 && !meu?.emitente ? null : passo === 2 && faltou.length ? (
        <Placa titulo="Falta só isto">{faltou.map((c) => <Fragment key={c}>{pecas[c]}</Fragment>)}</Placa>
      ) : null}

      {(!so || so === 'rntrc') && noPasso(2) ? (
      <Placa titulo={!passo ? 'Como você emite' : !meu?.emitente ? 'Você' : faltou.length ? 'O que já achamos' : 'Está tudo aqui: é só conferir'}>
      {passo ? null : caminhos.map((c) => (
        <Opcao key={c.caminho} texto={c.titulo} marcada={caminho === c.caminho} aoEscolher={() => setCaminho(c.caminho)}>
          <Text style={estilos.ajuda}>{c.explicacao}</Text>
        </Opcao>
      ))}

      {!!caminho && (
        <>
            <>
              {passo && meu?.emitente ? (
                <>
                  {deQuem}
                  <Text style={estilos.ajuda}>Veio do seu certificado, da Receita, da SEFAZ e da ANTT. Toque no que precisar trocar.</Text>
                  {conferidas.map((c) => <Fragment key={c}>{pecas[c]}</Fragment>)}
                </>
              ) : (
                <>
              {pecas.celular}
              {pecas.nome}
              {pecas.rntrc}
              {pecas.pix}
                </>
              )}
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

      {so || !noPasso(1) ? null : <CertificadoDoParceiro aoConfirmar={aoConfirmarDoParceiro} />}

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

      {(!so || so === 'emitente') && !passo && caminho === 'Certificado próprio' && meu?.emitente ? placaDoEmitente : null}

      {fechado && !so && (
        <>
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
        </>
      )}
      {!!cadastro?.caminhoneiro && (
        <>
          {(!so || so === 'caminhao') && noPasso(3) ? (
          <Placa titulo="Veículos">
          {cadastro.veiculos.map((v) => (
            <View key={v.name} style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 8 }}>
              <Text style={[estilos.rotulo, { flex: 1, marginBottom: 0 }]}>{`${v.tipo} ${br.placa(v.placa)}, tara ${br.peso(v.tara)}`}</Text>
              <ComPergunta nome={`Remover ${br.placa(v.placa)}`} texto="Remover" depois="O veículo sai do seu cadastro e das Notas abertas." acao={() => agir(() => chamar('rota.nucleo.cadastro.remover_veiculo', { nome: v.name }), 'Veículo removido.', 'veiculo')} />
            </View>
          ))}
          {fotografar ? (
            <FotoDoCaminhao
              aoLer={({ tipo, ...lido }, recadoDaLeitura) => {
                setVeiculo({ tipo: String(tipo || veiculo.tipo), ...Object.fromEntries(Object.entries(lido).filter(([, v]) => v).map(([c, v]) => [c, String(v)])) });
                setFotografar(false);
                setOnde('leitura');
                setAviso(recadoDaLeitura ?? 'Documento lido. Confira e diga só o peso.');
              }}
              aMao={() => setFotografar(false)}
            />
          ) : (
            <>
          {recado('leitura')}
          <Campo rotulo={`Peso do ${veiculo.tipo === 'Reboque' ? 'reboque' : 'caminhão'} vazio (tara), em kg`} formato="numero" ajuda="Está escrito no próprio veículo, com a palavra TARA." valor={veiculo.tara} mudar={(v) => setVeiculo({ ...veiculo, tara: v })} />
          {levaCarga(veiculo) && <Campo rotulo="Capacidade (kg)" formato="numero" valor={veiculo.cap_kg} mudar={(v) => setVeiculo({ ...veiculo, cap_kg: v })} />}
          <CampoPreenchido rotulo="Placa" formato="placa" valor={veiculo.placa} mudar={(v) => setVeiculo({ ...veiculo, placa: v })} />
          <EscolhaQueRecolhe rotulo="É caminhão ou reboque" opcoes={{ Tração: 'Caminhão', Reboque: 'Reboque' }} valor={veiculo.tipo} mudar={(v) => setVeiculo({ ...veiculo, tipo: v })} />
          <CampoEstado rotulo="Estado da placa" valor={ufDaPlaca} mudar={(uf) => setVeiculo({ ...veiculo, uf })} />
          <TiposDoVeiculo veiculo={veiculo} mudar={setVeiculo} />
          {/* A agenda e o piso do Frete contam os eixos: sem a foto, a pessoa diz. */}
          {veiculo.eixos || comFrete() ? <CampoPreenchido rotulo="Número de eixos" formato="numero" valor={veiculo.eixos} mudar={(v) => setVeiculo({ ...veiculo, eixos: v })} /> : null}
            </>
          )}
          {veiculo.tipo === 'Reboque' && temCaminhao && !temReboque ? <Text style={estilos.ajuda}>O cavalo mecânico só emite com um reboque.</Text> : null}
          {recado('veiculo')}
          {fotografar ? null : <Botao texto="Salvar veículo" acao={incluir} secundario={!passo} />}
          {passo && !faltaVeiculo ? <Botao texto="Terminar" acao={terminar} secundario={!fotografar} /> : null}
          </Placa>
          ) : null}

          {/* A apólice própria entra em cada Nota em que o seguro é seu (#85). */}
          {(!so || so === 'seguro') && !passo ? (
          <Placa titulo={so ? 'A sua apólice' : 'Seguro da carga'}>
          <Text style={estilos.ajuda}>Se você tem apólice própria, guarde aqui: ela entra sozinha em cada nota em que o seguro é seu. O número da averbação é outro: a seguradora dá um em cada viagem, depois que recebe o CT-e, e você digita na nota.</Text>
          <CampoSeguradora valor={apolice} mudar={(novo) => setApolice((atual) => ({ ...atual, ...novo(atual) }))} />
          <Campo rotulo="Número da apólice" valor={apolice.apolice} mudar={(v) => setApolice({ ...apolice, apolice: v })} />
          {recado('apolice')}
          <Botao texto="Salvar apólice" acao={() => agir(() => chamar('rota.nucleo.cadastro.salvar_apolice', apolice), 'Apólice salva.', 'apolice')} secundario={!digitouApolice} />
          {!!cadastro.apolice && (
            <ComPergunta
              nome="Remover apólice"
              depois="Ela deixa de entrar nas próximas Notas."
              acao={() => agir(async () => (setApolice({ seguradora: '', seguradora_cnpj: '', apolice: '' }), chamar('rota.nucleo.cadastro.remover_apolice')), 'Apólice removida.', 'apolice')}
            />
          )}
          </Placa>
          ) : null}
        </>
      )}
    </Tela></Chegou>
  );
}
