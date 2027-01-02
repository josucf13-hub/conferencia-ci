// O que as partes da tela Criar nota (src/app/nota.tsx) dividem: os tipos da Nota, as rotas da API, a situação
// derivada, a paleta e as peças de tela (Placa, Linhas, CamposDaParte, LerCodigo).
import { Fragment, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { chamar } from '../api';
import { CampoData } from '../data';
import { CampoCidade } from '../cidade';
import { Botao, Campo, Resumo } from '../componentes';
import { conferirNoAparelho, escolherELerArquivo, fotografarELer, type Conferencia, type Duvida, type Leitura, type Lido, type OpcoesDaFoto } from '../danfe';
import * as br from '../formatos';
import { Icone } from '../icone';
import { LeitorDaDanfe } from '../leitor';
import type { Liberacao } from '../liberacao';
import { CampoNcm, CampoSeguradora } from '../lista-oficial';
import { Recolhido, botoes, ComOuvir, e as p, LinhaLink } from '../pecas';
import { completar, documentoCerto, soDocumento } from '../preencher';
import type { PassoAPasso } from '../procuracao';
import { chave as daChave } from '../formatos';
import { DA_PARTE, PARTE, comoDigita, formatoDe, limpar } from './campos';
import type { Formulario } from './formulario';
import { clientes, dicas, type Dica } from './sugestoes';
import { cor, espaco, letra, raio } from '../tema';

export const API = 'rota.emissor.emissao';
export const EVENTOS = 'rota.emissor.eventos'; // cancelar, encerrar, incluir condutor, carta de correção e insucesso na entrega (#60)
export const SUB = 'rota.emissor.subcontratacao'; // o CT-e e o MDF-e da transportadora (#86)
export const NFF = 'rota.emissor.nff'; // a SVRS recusou a série do MDF-e: ele sai na Nota Fiscal Fácil (#65)

export type Linha = [campo: string, rotulo: string, numero?: boolean];
export type Parte = Record<string, string>;
export type Parcela = { vencimento: string; valor: number };
export type Aberta = { name: string; origem_municipio?: string; destino_municipio?: string; proxima_coleta?: string | null };
export type Documento = {
  tipo: string; situacao: string; cstat?: string; motivo?: string; chave?: string; grupo?: string; qrcode?: string | null; numero?: number | null; autorizado_em?: string | null;
  pdf_pronto?: boolean;
  tentativa_em?: string | null; tentativa_hash?: string | null; // a entrega que não deu certo, contada por quem preparou a Nota (#111)
};
/** rota/emissor/situacao.py, `Codigo`. */
export type Codigo =
  | 'Recusado' | 'Sem resposta' | 'Parou no meio' | 'Não saiu' | 'Registrado' | 'Falta a averbação' | 'Falta a coleta' | 'MDF-e da transportadora'
  | 'Espera quem leva' | 'MDF-e na Nota Fiscal Fácil' | 'MDF-e anterior aberto' | 'Sem vínculo';
export type NomeDaAcao = 'Cancelar' | 'Encerrar' | 'Incluir condutor' | 'Carta de correção' | 'Insucesso na entrega' | 'Cancelar insucesso';
/** `ate`: o fim do prazo. `antes`: onde encerrar o MDF-e para depois cancelar o CT-e. `so_o_ciot`: não há documento autorizado, só o CIOT que o app gerou (#89). `sem_mdfe`: os estados da carga que ficou sem MDF-e com os outros já encerrados. `chaves`: os CT-e que aceitam o insucesso na entrega ou o cancelamento dele. */
export type Acao = { pode: boolean; motivo?: string | null; ate?: string | null; antes?: { municipio: string; uf: string } | null; so_o_ciot?: boolean; sem_mdfe?: string[] | null; chaves?: string[] };
/** `sem_*`: por que não dá mais; vazio, dá. `pagadores`: para quem o frete pode passar. `em_curso`: a correção já começada. */
export type CteParaCorrigir = {
  chave: string; numero: number; grupo: string | null; valor: number; peso: number; valor_carga: number;
  substituto_ate: string; desacordo_ate: string; sem_substituto: string | null; sem_complementar: string | null;
  pagadores: Record<string, string>; em_curso: string | null; feitas: { nota: string; tipo: 'Complementar' | 'Substituto' }[]; mensagem: string;
};
/** O que a ANTT respondeu do RNTRC e do CIOT desta Nota (rota.emissor.antt.quadro). */
export type Antt = { itens: { campo: 'rntrc' | 'ciot'; situacao: 'Confirmado' | 'Problema' | 'Ainda não conferido'; texto: string | null; em: string | null }[]; multa: string | null };

export type Nota = Record<string, unknown> & {
  antt?: Antt | null;
  parcelas?: Parcela[]; // o frete a prazo (#55)
  name: string;
  situacao: string;
  preparo?: string | null;
  ciot_gerado?: 0 | 1;
  marca?: string | null; // SIMULADO ou HOMOLOGAÇÃO DA SEFAZ: o ambiente em que esta Nota nasceu
  motivo_situacao?: string;
  motivo_codigo?: Codigo | null; // o que a tela lê no lugar da frase (rota/emissor/situacao.py)
  mdfe_cancelado?: string | null; // o MDF-e cancelou e o CT-e não: o que fazer agora
  pendencias: string[];
  campos_com_erro?: { campo: string; texto: string }[]; // onde marcar cada falta ou recusa: `peso`, `remetente.nome`
  motivo_do_cancelamento?: string | null;
  placa?: string | null; // a do MDF-e autorizado; sem ele, a do cadastro
  documentos: Documento[];
  ctes_que_faltam?: string[]; // as entregas sem CT-e, quando outra já saiu
  /** Menos números de averbação do que CT-e, sem a pessoa dizer que valem para todos. */
  averbacao_em_duvida?: { ctes: number; numeros: number } | null;
  eventos?: { tipo_evento: string; descricao?: string; chave?: string; registrado_em?: string | null; condutor?: string | null }[];
  participantes: (Parte & { papel: string })[];
  nfes: { chave: string }[];
  ciot_aviso?: { texto: string; mensagem: string } | null; // frete dentro da cidade sem CIOT (#66)
  valor_estadia?: number | null; // da coleta, posta pelo Frete (#105)
  so_estadia?: number; // a Nota só da Estadia (#106) ou a correção do CT-e: nada se digita, só Emitir
  cte_complementado?: string | null; // vazio na da Estadia é o frete dentro da cidade, que sai em NFS-e
  rntrc_aviso?: string | null; // Caminhoneiro com CNPJ com o RNTRC do CPF ou o caminhão só no CPF: avisa, não trava (#54)
  ciot_gera?: boolean; // o app gera o CIOT: pede as datas previstas (#89)
  ciot_aberto?: string | null; // a ANTT recusou encerrar ou cancelar: o CIOT ficou aberto (#89)
  acoes?: Partial<Record<NomeDaAcao, Acao>>; // o que ainda dá para fazer: quem decide é o servidor (rota/emissor/acoes.py)
  correcao?: CteParaCorrigir[]; // complementar ou substituir cada CT-e (rota/emissor/correcao.py)
  cte_substituido?: string | null;
  correcao_motivo?: string | null;
  antt_aviso?: string | null; // o aviso da ANTT ao transportador ou o da contingência: mostrar é obrigatório (#89)
  ligada?: number; // repasse pelo app (#114): o CT-e e o MDF-e da transportadora chegam sozinhos
  veiculo?: string | null;
  condutor_nome?: string | null;
  motorista?: string | null; // Empresa: o motorista da frota, que recebe os PDFs (#87)
  travados?: string[]; // o combinado no Frete fechado: só mostra, e o servidor recusa mudar (#101)
  reboques?: { reboque: string }[];
  modified?: string;
  evento_pedido?: string | null; // o que espera a resposta quando a situação é Emitindo por um evento
  ie_avisos?: { texto: string; de: string | null }[]; // de: emitente, remetente, destinatário... // inscrição estadual que não fecha com a regra do estado e NCM fora da tabela oficial
  icms_avisos?: { uf: string; texto: string }[]; // quem paga o ICMS do autônomo, por UF onde a viagem começa
  // Quanto cai na conta do autônomo: só para ele, e só antes de emitir (descontos_do_autonomo.quadro).
  descontos?: { valor: number; recebe: number; linhas: [string, number][]; por_conta: boolean; textos: string[] } | null;
  tributos?: { grupo: string | null; cfop: string; icms: string | null; ibs?: string | null; cbs?: string | null }[] | null; // prévia ao subir o rascunho (#68)
  previstos?: string | null; // "Vão sair 2 CT-e e 2 MDF-e" na Nota com várias entregas (#57)
  proxima_coleta?: string | null; // coletas em cidades diferentes: a próxima sai no toque em Coletei lá (#57)
  entregas?: Record<string, unknown>[];
  contratantes?: { documento: string; nome: string; forma: string; valor: number; adiantamento: number; prazo: number; vencimento: string | null }[]; // mais de uma Empresa na mesma viagem (#117)
  cte_simplificado?: { pode: boolean; motivos: string[] } | null; // um CT-e só para várias entregas (rota/emissor/simplificado.py)
  simplificado?: 0 | 1;
  mdfes_da_transportadora?: { name: string; chave?: string | null; pdf?: string | null }[]; // um por estado de descarga
  mdfe_dela?: 'falta' | 'guardado' | null; // o subcontratado que terminou no CT-e: o MDF-e da transportadora já está na Nota?
  // A recusa que não é de dado: aonde o botão principal leva. A `nota` é a da viagem com o MDF-e aberto.
  o_que_resolve?: { tipo: 'liberacao' | 'procuracao' | 'viagem' | 'emitir' | 'emitente' | 'suporte'; nota?: string } | null;
  passo_a_passo_uf?: Liberacao | null; // CNPJ ainda não liberado para o CT-e na UF, ou rejeição 203 (#83)
  passo_a_passo_procuracao?: PassoAPasso | null; // Autônomo na cidade: quem é a procuradora (#64)
  // O que sai na Nota Fiscal Fácil: a Nota inteira, de quem só tem CPF, ou só o MDF-e que a SVRS recusou (#65).
  nff?: { inteira?: boolean; mdfes?: number; passos: string[]; dados: [string, string, string][]; links?: [string, string][] } | null;
  so_na_nff?: boolean; // só com CPF, entre cidades: o app não emite
};
// Roda a ação, mostra o erro dela e, se ela devolve a Nota, põe a Nota na tela (useNota).
export type Agir = (acao: () => Promise<Nota | void>) => Promise<void>;

const lerDe = (nome: string) => `${API}.ler?nota=${encodeURIComponent(nome)}`;
export const lerNota = (nome: string): Promise<Nota> => chamar(lerDe(nome));
/** Onde o service worker guarda a Nota lida. */
export const urlDaNota = (nome: string) => `/api/method/${lerDe(nome)}`;

// O service worker guarda o PDF por este endereço: quem baixa e quem guarda (guardadas.ts) usam o mesmo.
export const urlDe = (nota: string, tipo: string, formato?: 'xml', chave?: string) =>
  `/api/method/${API}.baixar?nota=${encodeURIComponent(nota)}&tipo=${encodeURIComponent(tipo)}${formato ? `&formato=${formato}` : ''}${chave ? `&chave=${chave}` : ''}`;

/** O documento auxiliar em PDF de cada tipo (rota/emissor/emissao.py, `pdf`). */
export const PDF: Record<string, string> = { 'CT-e': 'DACTE', 'MDF-e': 'DAMDFE', 'NFS-e': 'DANFSe' };

const EDITAVEL = ['Rascunho', 'Pronta para emitir', 'Rejeitada', 'Só CT-e autorizado'];

export function estadoDa(nota?: Nota) {
  const situacao = nota?.situacao;
  const mdfeEDela = Boolean(nota?.subcontratacao) && nota?.mdfe_transportadora === 'Sim';
  // MDF-e cancelado e CT-e não: sai um MDF-e novo (o CT-e não é reenviado) ou se tenta cancelar o CT-e outra vez.
  const meioCancelada = Boolean(nota?.mdfe_cancelado);
  const semMdfe = situacao === 'Só CT-e autorizado' && !mdfeEDela;
  return {
    situacao,
    mdfeEDela,
    meioCancelada,
    editavel: !situacao || (EDITAVEL.includes(situacao) && !meioCancelada && (!nota?.nff || nota.nff.inteira)), // só o MDF-e na NFF: o CT-e já saiu
    esperando: semMdfe && (!nota?.averbacao || Boolean(nota.averbacao_em_duvida)), // o MDF-e espera a averbação (#85)
    semMdfe, // o CT-e saiu e a carga ainda não pode
    parada: situacao === 'Rejeitada' || (semMdfe && !nota?.nff && !meioCancelada), // a pessoa corrige e emite de novo
    // Voltou sem sair do app: certificado, imposto, CIOT ou cidade fora do Emissor Nacional.
    naoSaiu: situacao === 'Rascunho' || situacao === 'Pronta para emitir' ? nota?.motivo_situacao : undefined,
  };
}

export function Placa(props: { titulo: string; fala?: string; children: ReactNode }) {
  const { e } = useEstilos();
  return (
    <View style={e.placa}>
      <View style={{ marginBottom: 14 }}>
        <ComOuvir fala={props.fala}>
          <Text role="heading" aria-level={2} style={p.tituloPlaca}>
            {props.titulo}
          </Text>
        </ComOuvir>
      </View>
      {props.children}
    </View>
  );
}

// Estado dentro da placa: cor, ícone e palavra, nunca só a cor (design/DESIGN.md). Info é status; aviso e erro, alerta.
const TONS = {
  info: [cor.infoFundo, cor.info, 'info'],
  aviso: [cor.avisoFundo, cor.aviso, 'octagon-alert'],
  erro: [cor.erroFundo, cor.erro, 'octagon-alert'],
} as const;
export function Faixa({ texto, tom = 'info' }: { texto: string; tom?: keyof typeof TONS }) {
  const { e } = useEstilos();
  const [fundo, tinta, icone] = TONS[tom];
  return (
    <View role={tom === 'info' ? 'status' : 'alert'} style={[e.faixa, { backgroundColor: fundo }]}>
      <Icone nome={icone} tamanho={22} cor={tinta} />
      <Text style={[p.textoAviso, { color: tinta }]}>{texto}</Text>
    </View>
  );
}

/** O que o app já sabe, embaixo do campo vazio: um toque preenche, e a pessoa troca se quiser. */
export const Dicas = ({ lista, usar }: { lista: Dica[]; usar: (campos: Record<string, string>) => void }) =>
  lista.map((d) => <LinhaLink key={d.titulo + d.sub} icone="copy" titulo={d.titulo} sub={d.sub} acao={() => usar(d.campos)} />);

// O que o campo digitado traz junto: o CEP, a cidade da ponta dele.
const TRAZ: Record<string, [consulta: 'cep', de: string[], para: string[]]> = {
  cep_carga: ['cep', ['municipio', 'uf'], ['origem_municipio', 'origem_uf']],
  cep_descarga: ['cep', ['municipio', 'uf'], ['destino_municipio', 'destino_uf']],
};

// Um Campo por linha da lista, ligado aos campos do formulário.
export function Linhas({ f, lista }: { f: Formulario; lista: Linha[] }) {
  const { e } = useEstilos();
  const usar = (novos: Record<string, string>) => (Object.keys(novos).forEach(f.corrigido), f.setCampos((c) => ({ ...c, ...novos })));
  const linha = ([campo, rotulo]: Linha) => {
    const formato = formatoDe(campo);
    if (f.travados.includes(campo)) return <Resumo key={campo} e={e} rotulo={rotulo} valor={formato ? br.mostrar(formato, f.campos[campo], false) : f.campos[campo]} />;
    const props = { e, rotulo, valor: f.campos[campo], mudar: f.mudar(campo), erro: f.erros[campo] };
    const traz = TRAZ[campo];
    if (traz) {
      const [consulta, de, para] = traz;
      props.mudar = (v) => {
        f.mudar(campo)(v);
        completar(consulta, v, de).then((achou) => {
          if (!achou) return;
          const lido = achou.campos({}) as Record<string, string>;
          f.setCampos((c) => (c[para[0]] ? c : { ...c, ...Object.fromEntries(de.filter((k) => lido[k]).map((k) => [para[de.indexOf(k)], lido[k]])) }));
        });
      };
    }
    const uf = campo.replace('_municipio', '_uf');
    if (uf !== campo) {
      const parte = campo === 'origem_municipio' ? f.remetente : f.destinatario;
      const sugestoes = [{ municipio: parte.municipio, uf: parte.uf, de: campo === 'origem_municipio' ? 'Cidade do remetente' : 'Cidade do destinatário' }];
      return <CampoCidade key={campo} {...props} uf={f.campos[uf]} sugestoes={sugestoes} mudar={(cidade, estado) => (f.mudar(campo)(cidade), f.mudar(uf)(estado))} />;
    }
    if (campo === 'ncm') return <CampoNcm key={campo} {...props} rotulo="NCM (nome da carga ou 8 números)" produto={f.campos.produto} />;
    if (campo === 'seguradora' && lista.some(([c]) => c === 'seguradora_cnpj')) return null; // o campo do CNPJ cuida dos dois
    if (campo.startsWith('seguradora')) {
      const mudar = (novo: Parameters<Parameters<typeof CampoSeguradora>[0]['mudar']>[0]) => {
        ['seguradora', 'seguradora_cnpj'].forEach(f.corrigido);
        f.setCampos((c) => ({ ...c, ...novo(c) }));
      };
      return <CampoSeguradora key="seguradora" e={e} valor={f.campos} erros={f.erros} mudar={mudar} />;
    }
    if (campo === 'viagem_inicio' || campo === 'viagem_fim') return <CampoData key={campo} {...props} atalhos />;
    // Com um CT-e por entrega, vem um número para cada: numa linha só, o navegador colaria um no outro.
    const varios = campo === 'averbacao' && (f.entregas.length > 0 || /\n/.test(f.campos[campo] ?? ''));
    return <Campo key={campo} {...props} {...comoDigita(campo)} {...(varios ? { rotulo: 'Números da averbação (um por linha)', linhas: true } : null)} />;
  };
  return lista.map((l) => (
    <Fragment key={l[0]}>
      {linha(l)}
      <Dicas lista={dicas(l[0], f)} usar={usar} />
    </Fragment>
  ));
}

// O CNPJ preenche nome e endereço; o CEP, rua, bairro, cidade e UF (src/preencher.ts).
// so: os campos que aparecem; sem ele, todos.
export function CamposDaParte({ f, titulo, parte, valor, setValor, so, aoTrocar }: { f: Formulario; titulo: string; parte: string; valor: Parte; setValor: Dispatch<SetStateAction<Parte>>; so?: string[]; aoTrocar?: (antes: Parte, nova: Parte) => void }) {
  const { e } = useEstilos();
  const [aviso, setAviso] = useState('');
  const doDocumento = useRef<Parte>({}); // a parte como estava com o último CPF ou CNPJ inteiro: ele se apaga antes de digitar o outro
  const mudar = (campo: string) => (v: string) => {
    if (documentoCerto(soDocumento(valor.documento))) doDocumento.current = valor;
    const antes = doDocumento.current;
    // Outra empresa: o nome, a inscrição e o endereço da anterior saem. O número lido errado na folha só se corrige.
    const trocou = campo === 'documento' && Boolean(antes.documento) && documentoCerto(soDocumento(v)) && soDocumento(v) !== soDocumento(antes.documento);
    setValor((atual) => ({ ...atual, ...(trocou ? limpar({}) : {}), [campo]: v }));
    if (trocou) {
      doDocumento.current = {};
      aoTrocar?.({ ...antes, ...valor }, {});
    }
    f.corrigido(`${parte}.${campo}`);
    f.parteCorrigida(valor);
    if (campo === 'documento') setAviso('');
    completar(campo, v, DA_PARTE).then((achou) => {
      if (!achou) return;
      setValor(achou.campos);
      if (trocou) aoTrocar?.({}, achou.campos<Parte>({}));
      if (achou.aviso) setAviso(achou.aviso);
    });
  };
  const papel = titulo === 'Transportadora' ? 'Tomador' : titulo.split(' ')[0];
  const usados = clientes(f.recentes, papel, valor, so ?? DA_PARTE);
  return (
    <Placa titulo={titulo}>
      <Dicas
        lista={usados.map((c) => ({ titulo: c.nome!, sub: [br.documento(c.documento!), c.municipio && `${c.municipio} (${c.uf})`].filter(Boolean).join(', '), campos: limpar(c as Parte) }))}
        usar={(novos) => (setValor((atual) => ({ ...novos, ...Object.fromEntries(Object.entries(atual).filter(([, v]) => v)) })), DA_PARTE.forEach((c) => f.corrigido(`${parte}.${c}`)))}
      />
      {PARTE.filter(([campo]) => !so || so.includes(campo)).map(([campo, rotulo]) => {
        const props = { e, rotulo: `${rotulo} ${titulo === 'Transportadora' ? 'da' : 'do'} ${titulo.toLowerCase()}`, valor: valor[campo], mudar: mudar(campo), erro: f.erros[`${parte}.${campo}`] };
        if (campo === 'municipio') return <CampoCidade key={campo} {...props} uf={valor.uf} mudar={(municipio, uf) => (setValor((atual) => ({ ...atual, municipio, uf })), f.corrigido(`${parte}.municipio`))} />;
        return <Campo key={campo} {...props} {...comoDigita(campo)} />;
      })}
      {!!aviso && <Faixa tom="aviso" texto={aviso} />}
      {f.avisosDe(valor).map((texto) => <Faixa key={texto} tom="aviso" texto={texto} />)}
    </Placa>
  );
}

// O botão que abre e fecha a câmera e o leitor do código de barras. Com modelo (57 ou 58), a chave se confere no
// aparelho; sem ele, é a DANFE, conferida no servidor.
export function LerCodigo(props: { texto: string; aberto: boolean; alternar: () => void } & Omit<Parameters<typeof LeitorDaDanfe>[0], 'estilo' | 'conferir'>) {
  const { texto, aberto, alternar, ...leitor } = props;
  const { e } = useEstilos();
  const modelo = leitor.modelo;
  return (
    <>
      <Botao e={e} texto={aberto ? 'Fechar a câmera' : texto} acao={alternar} secundario />
      {aberto && <LeitorDaDanfe {...leitor} conferir={modelo ? async (chave) => conferirNoAparelho(chave, modelo) : undefined} estilo={e.texto} />}
    </>
  );
}

/** As duas chaves lidas da mesma folha não batem: quem escolhe é a pessoa, olhando o papel. */
export function QualChave({ duvida, escolher, nenhuma }: { duvida: Duvida; escolher: (como: () => Promise<Lido>) => void; nenhuma: () => void }) {
  const { e } = useEstilos();
  return (
    <>
      <Faixa tom="aviso" texto="O código de barras e o número impresso não são iguais. Olhe a chave de acesso na DANFE e toque na que está no papel." />
      {duvida.duvida.map(({ chave }) => <Botao key={chave} e={e} texto={daChave(chave)} acao={() => escolher(() => duvida.com(chave))} secundario />)}
      <Botao e={e} texto="Nenhuma das duas" acao={nenhuma} secundario />
    </>
  );
}

/** A DANFE de uma carga: a foto da folha é o jeito principal, e a chave sai do código de barras dela. O arquivo, a foto já
 *  guardada e a câmera no código ficam em "Mandar de outro jeito". `de`: " da entrega 2", para cada botão dizer de qual carga é. */
export function LerDanfe({ nota, de = '', agir, aoLer, guardar }: { nota?: string; de?: string; agir: Agir; guardar?: OpcoesDaFoto['guardar']; aoLer: (lida: Partial<Leitura> & { chave: string; conferencia: Conferencia }) => void }) {
  const { e } = useEstilos();
  const [aberto, setAberto] = useState(false);
  const [codigo, setCodigo] = useState<Conferencia>(); // lido pela câmera: a foto só completa o resto
  const [duvida, setDuvida] = useState<Duvida>();
  const levar = (lida: Parameters<typeof aoLer>[0]) => (setCodigo(undefined), setDuvida(undefined), aoLer(lida));
  const ler = (como: () => Promise<Lido | undefined>) => () => agir(async () => {
    const lida = await como();
    if (lida && 'duvida' in lida) setDuvida(lida);
    else if (lida) levar(lida);
  });
  if (duvida) return <QualChave duvida={duvida} escolher={(como) => void ler(como)()} nenhuma={() => (setDuvida(undefined), setCodigo(undefined))} />;
  return (
    <>
      {codigo ? <Faixa texto="Código lido. Agora tire uma foto da folha inteira." /> : null}
      <Botao e={e} texto={`Tirar foto da ${codigo ? 'folha inteira' : 'DANFE'}${de}`} acao={ler(() => fotografarELer(nota, { guardar }, true, codigo?.chave))} secundario />
      {codigo ? <Botao e={e} texto={`Seguir só com o código${de}`} acao={() => levar({ ...codigo, conferencia: codigo })} secundario /> : null}
      <Recolhido titulo={`Mandar de outro jeito${de}`}>
        <Botao e={e} texto={`Enviar o arquivo da nota (XML ou PDF)${de}`} acao={ler(() => escolherELerArquivo(nota, undefined, codigo?.chave))} secundario />
        <Botao e={e} texto={`Escolher uma foto${de}`} acao={ler(() => fotografarELer(nota, { guardar }, false, codigo?.chave))} secundario />
        {codigo ? null : <LerCodigo texto={`Ler código de barras da DANFE${de}`} aberto={aberto} alternar={() => setAberto(!aberto)} nota={nota} aoLer={(c) => (setAberto(false), setCodigo(c))} />}
      </Recolhido>
    </>
  );
}

// Paleta Mata (src/tema.ts): o verde da ação só no que se toca, o âmbar só para estado. Placa, campo, opção e botões
// com as medidas das peças comuns (pecas.tsx), como no protótipo; o espaço entre as placas é o gap da Tela.
const DIA = { fundo: cor.fundo, texto: cor.tinta, verde: cor.acao, sobreVerde: cor.sobreAcao, ambar: cor.aviso, erro: cor.erro, borda: cor.controle };

function estilos(c: typeof DIA) {
  return StyleSheet.create({
    tela: { alignItems: 'center', padding: 16, paddingBottom: 48, backgroundColor: c.fundo, minHeight: '100%' },
    titulo: { marginVertical: 16, fontFamily: letra.titulo, fontSize: 28, fontWeight: letra.pesoTitulo, color: c.texto },
    placa: { width: '100%', backgroundColor: cor.bloco, borderRadius: raio.placa, borderWidth: 1, borderColor: cor.bordaPlaca, padding: espaco.placa - 1 },
    secao: { ...p.tituloPlaca, marginBottom: 14 },
    campo: { ...botoes.campo, width: '100%', marginBottom: 14 },
    rotulo: botoes.rotulo,
    texto: { ...botoes.texto, marginBottom: 8 },
    apoio: { ...p.apoio, marginBottom: 8 },
    estado: { fontFamily: letra.texto, fontSize: 20, fontWeight: '700', color: c.ambar, marginBottom: 8 },
    entrada: botoes.entrada,
    erro: { width: '100%', maxWidth: 560, fontFamily: letra.texto, fontSize: 18, color: c.erro, marginBottom: 12, textAlign: 'center' },
    opcao: botoes.opcao,
    marcada: botoes.marcada,
    botao: { ...botoes.botao, width: '100%', marginTop: 8 },
    textoBotao: botoes.textoBotao,
    ocupado: botoes.ocupado,
    textoOcupado: botoes.textoOcupado,
    botaoSecundario: { ...botoes.botaoSecundario, width: '100%', marginTop: 8 },
    textoSecundario: botoes.textoSecundario,
    faixa: { ...p.aviso, marginBottom: 8 },
  });
}
const DE_DIA = estilos(DIA);
// Escolha e Opcao: o texto da opção sem a margem de baixo do parágrafo, centrado na caixa.
const DE_OPCOES = { ...DE_DIA, texto: botoes.texto };

export function useEstilos() {
  return { cores: DIA, e: DE_DIA, escolha: DE_OPCOES };
}

/** O autorizador não respondeu e o worker tenta de novo sozinho (rota/emissor/envio.py, `esperar`). */
export const foraDoAr = (nota: Nota) => nota.situacao === 'Emitindo' && nota.motivo_codigo === 'Sem resposta';
/** O trabalho caiu no meio, e o app tenta de novo sozinho (rota/emissor/envio.py, `retomar` e `parar`). */
export const parou = (nota: Nota) => nota.situacao === 'Emitindo' && nota.motivo_codigo === 'Parou no meio';
/** A Nota que corrige um CT-e (rota/emissor/correcao.py). A da Estadia e a do complemento, do Frete, também são só o documento. */
export const eCorrecao = (nota: Nota) => Boolean(nota.correcao_motivo || nota.cte_substituido);
export const daCidade = (nota: Nota) => nota.documentos.some((d) => d.tipo === 'NFS-e');
/** Quem autoriza os documentos da Nota: a NFS-e é do Emissor Nacional, não da SEFAZ. */
export const autorizador = (nota: Nota) => (daCidade(nota) ? 'O Emissor Nacional' : 'A SEFAZ');
/** A frase é a resposta do autorizador, e não um aviso do app. Sem código, a Nota é de antes dele. */
export const respondeu = (nota: Nota) => !nota.motivo_codigo || nota.motivo_codigo === 'Recusado' || nota.motivo_codigo === 'Registrado';

/** Quem está em cada ponta da viagem, na ordem das entregas: a origem da Nota é a da primeira e o destino, o da última. */
export function nomesDe(nota: Nota, papel: string): string[] {
  const campo = ({ Remetente: 'remetente', Destinatário: 'destinatario' } as Record<string, string>)[papel];
  const partes = nota.participantes.filter((x) => x.papel === papel);
  const entregas = campo ? (nota.entregas ?? []) : [];
  const daVez = entregas.length ? entregas.map((x) => partes.find((y) => y.documento === x[campo])) : partes.slice(0, 1);
  return daVez.map((x) => x?.nome ?? '');
}

/** "A", "A e B" ou "A, B e C". */
export const emLista = (itens: string[]) => [itens.slice(0, -1).join(', '), ...itens.slice(-1)].filter(Boolean).join(' e ');
