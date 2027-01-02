// Início do Nota Fácil Caminhoneiro, o do protótipo aprovado: um cartão com o que fazer agora (pagar, encerrar a viagem, enviar o
// certificado, conferir a Nota pronta ou criar outra), as últimas Notas e o que a pessoa precisa para emitir.
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { Text, View, type LayoutChangeEvent } from 'react-native';

import { chamar } from '../api';
import { Bloco, Carregando, Chegou, Osso, OssoLinhas, OssoNotas, OssoTitulo } from '../carregando';
import { Botao } from '../componentes';
import { Convites, type Convite } from '../convites';
import { lerFoto, levarDanfe } from '../danfe';
import { escolherFoto } from '../arquivo';
import { proximoPasso } from '../empresa/comum';
import { EVENTOS, estadoDa, nomesDe } from '../nota/comum';
import { Cartoes } from '../nota/documentos';
import { useNota } from '../nota/emissao';
import { useAcoesDepoisDeEmitir } from '../nota/eventos';
import { AindaNaoEmite, cadastroMudou, ParaEmitir, useParaEmitir, useSoDirige } from '../para-emitir';
import { linhaDoPlano, type Plano } from '../linha-do-plano';
import {
  Aviso, botoes, BotaoLink, CartoesDeNota, Coluna, data, Duas, e, Lembretes, LinhaDoTempo, LinhaLink, LinhaNota, Lista, LinkTexto, Placa, real, Recolhido, Tela, Texto, Trajeto, useLargo,
  type ListaDeNotas, type ResumoDaNota,
} from '../pecas';
import { EntradaDoFrete } from '../entrada-do-frete';
import { FORMA_DO_INICIO, guardadas, guardarAutorizadas } from '../guardadas';
import { NoAparelho } from '../no-aparelho';
import { avisosDasNotas, InicioDoPainel } from '../inicio-do-painel';
import { rascunhosDaNota, semSinal as ehSemSinal, subir } from '../rascunho';
import type { Rascunho } from '../rascunho-guardado';
import { refazer, useSemSinal, useVez } from '../sinal';
import { porque } from '../mensagem';
import { lembrarNotas } from '../nota/carregando';
import Viagens from './viagens';

const cidade = (municipio?: unknown, uf?: unknown) => (municipio ? `${municipio}${uf ? ` (${uf})` : ''}` : 'A definir');

const COMECE = 'Comece pela DANFE, a folha que vem com a mercadoria. O app lê e monta a Nota para você conferir.';
const A_MAO = 'Sem sinal, preencha à mão. O app guarda o rascunho e, quando o sinal voltar, você confere e emite.';

export default function Inicio() {
  const para = useParaEmitir();
  const [entrou, setEntrou] = useState(false); // acabou de aceitar o convite da equipe: fica aqui porque quem só dirigia troca de tela
  return useSoDirige() ? <Viagens aoEntrar={setEntrou} /> : <DeQuemEmite para={para} entrou={entrou} setEntrou={setEntrou} />;
}

// A forma da última vez, guardada neste aparelho: a espera já abre com os avisos e a altura do cartão de cima. Só números.
const antes = { avisos: 0, alturaDosAvisos: 0, alturaDoCartao: 0, ...JSON.parse(globalThis.localStorage?.getItem(FORMA_DO_INICIO) ?? '{}') };
const lembrarForma = (parte: Partial<typeof antes>) => globalThis.localStorage?.setItem(FORMA_DO_INICIO, JSON.stringify(Object.assign(antes, parte)));
// Coberta por outra tela, esta mede zero: esse não conta.
const medir = (qual: 'alturaDosAvisos' | 'alturaDoCartao') => (x: LayoutChangeEvent) => void (x.nativeEvent.layout.height && lembrarForma({ [qual]: x.nativeEvent.layout.height }));

function DeQuemEmite({ para, entrou, setEntrou }: { para: ReturnType<typeof useParaEmitir>; entrou: boolean; setEntrou: (v: boolean) => void }) {
  const [notas, setNotas] = useState<ResumoDaNota[]>();
  const [plano, setPlano] = useState<Plano>();
  const [aberta, setAberta] = useState<string>(); // a Nota com o MDF-e aberto há mais tempo
  const [rascunhos, setRascunhos] = useState<Rascunho[]>([]);
  const [naEmpresa, setNaEmpresa] = useState<boolean>(); // o certificado da Empresa fica na tela dela
  const [semFrota, setSemFrota] = useState(false); // Empresa sem caminhão: só prepara a Nota para o TAC (#88)
  const [passo, setPasso] = useState<ReturnType<typeof proximoPasso>>(); // o Gestor que ainda não terminou o cadastro
  const [convites, setConvites] = useState<Convite[]>([]);
  const [lido, setLido] = useState(false); // o plano, a Empresa e o MDF-e aberto já responderam, ou não vão responder
  const [notasLidas, setNotasLidas] = useState(false); // idem
  const [pronto, setPronto] = useState(false); // dali em diante os blocos não voltam
  const [erro, setErro] = useState('');
  const [noAparelho, setNoAparelho] = useState<ResumoDaNota[]>([]); // sem internet, as Notas que ainda abrem
  const largo = useLargo();
  const semSinal = useSemSinal();
  const vez = useVez(); // o sinal voltou: tudo é buscado de novo
  const viagem = useNota(aberta, () => undefined);
  const rotaDaViagem = viagem.nota ? (
    <Trajeto
      de={{ nome: cidade(viagem.nota.origem_municipio), sub: nomesDe(viagem.nota, 'Remetente')[0] }}
      para={{ nome: cidade(viagem.nota.destino_municipio), sub: nomesDe(viagem.nota, 'Destinatário').at(-1) }}
    />
  ) : null;
  const { descarga } = useAcoesDepoisDeEmitir(viagem.nota, viagem.agir, {
    antes: rotaDaViagem,
    depois: aberta ? <BotaoLink secundario href={{ pathname: '/nota', params: { nome: aberta } }} texto="Ainda não, ver a Nota" /> : null,
  });
  const situacaoDaViagem = estadoDa(viagem.nota).situacao;

  useEffect(() => {
    const doPlano = chamar('rota.nucleo.plano.meu_plano').then(setPlano, () => undefined);
    const daEmpresa = chamar('rota.nucleo.empresa.minha').then((m) => {
      setNaEmpresa(Boolean(m?.empresa));
      setConvites(m?.convites ?? []);
      setPasso(proximoPasso(m ?? undefined));
      setSemFrota(Boolean(m?.empresa) && !m.veiculos?.some((v: { tipo: string }) => v.tipo === 'Tração'));
    }, () => undefined);
    const daViagem = chamar(`${EVENTOS}.mdfe_abertos`).then((lidas: { name: string }[]) => setAberta(lidas?.[0]?.name), () => undefined);
    Promise.all([doPlano, daEmpresa, daViagem]).then(() => setLido(true));
    const lerRascunhos = () => rascunhosDaNota().then(setRascunhos, () => undefined);
    lerRascunhos();
    subir().then(lerRascunhos, () => undefined); // o que subiu sai do cartão
  }, [vez]);
  // Encerrada a viagem, a lista muda junto.
  useEffect(() => {
    chamar('rota.emissor.notas.listar').then(
      (lida: ListaDeNotas) => {
        setNotas(lida.notas);
        lembrarNotas(lida.notas);
        setErro('');
        setNoAparelho([]);
        guardarAutorizadas(lida.notas).catch(() => undefined);
      },
      (x: Error) => {
        setErro(ehSemSinal(x) ? '' : porque(x)); // sem sinal, a faixa já avisa
        guardadas().then(setNoAparelho, () => undefined);
      },
    ).finally(() => setNotasLidas(true));
  }, [situacaoDaViagem, vez]);

  const semCertificado = Boolean(para.posso && !para.posso.certificado && !para.soCpf && naEmpresa === false);
  const soConvite = semCertificado && Boolean(convites?.length); // quem foi convidado entra pela Empresa: o certificado é dela
  // A câmera abre já no toque; com a foto na mão, Criar nota lê ao abrir. Quem desiste continua no Início.
  const fotografar = async () => {
    const foto = await escolherFoto(true);
    if (!foto) return;
    levarDanfe((aoEscolher, _chave, guardar) => lerFoto(foto, undefined, { aoEscolher, guardar }));
    router.push('/nota');
  };
  // Quem faz sempre o mesmo frete repete a última Nota daqui. Com a viagem aberta, o que vem antes é encerrar.
  const ultima = aberta || semFrota ? undefined : notas?.find((n) => ['Autorizada', 'Encerrada'].includes(n.situacao) && !n.preparo);
  const repetir = () =>
    chamar('rota.emissor.emissao.copiar', { nota: ultima!.name }).then(
      (nome: string) => router.push({ pathname: '/nota', params: { nome } }),
      (x) => setErro(porque(x)),
    );
  const avisos = avisosDasNotas(notas);
  const pronta = notas?.find((n) => n.situacao === 'Pronta para emitir' && !n.preparo);

  // O painel do computador; sem sinal, com o plano parado ou sem certificado, a tela é a do celular em duas colunas.
  const comecando = notas?.length ? undefined : passo;
  const noPainel = largo && !semSinal && !plano?.bloqueio && !semCertificado && !comecando;

  // Tudo de uma vez: cada resposta que chegava trocava o cartão de cima e empurrava o resto.
  const chegou = semSinal || (lido && notasLidas && Boolean(para.posso || para.erro) && (!aberta || Boolean(viagem.nota || viagem.erro)));
  if (chegou && !pronto) setPronto(true);
  useEffect(() => void (pronto && lembrarForma({ avisos: avisos.length })), [pronto, avisos.length]);

  const contador = <LinhaLink icone="files" titulo="Sou contador" sub="Notas de quem convidou você" href="/contador" />;
  const ajuda = <LinhaLink icone="circle-help" titulo="Ajuda e chamados" sub="Fale com a equipe" href="/chamados" />;

  const paraVoltar = plano?.situacao === 'Assinada' ? 'Pague a mensalidade para criar Nota nova' : 'Assine o plano para criar Nota nova';
  const agora = plano?.bloqueio ? (
    <>
      <Placa titulo={paraVoltar} fala={`${paraVoltar}. ${plano.bloqueio} Você ainda encerra o MDF-e, cancela dentro do prazo e baixa o que já emitiu.`}>
        <Texto>{plano.bloqueio}</Texto>
        <BotaoLink href="/plano" icone="receipt" texto="Ver o plano" />
      </Placa>
      <Placa titulo="O que você ainda faz">
        <Lembretes itens={['Encerrar o MDF-e', 'Cancelar dentro do prazo', 'Baixar o que você já emitiu']} />
        <Text role="heading" aria-level={2} style={e.tituloPlaca}>O que parou</Text>
        <Lembretes nao itens={['Criar e emitir Nota nova']} />
      </Placa>
    </>
  ) : semSinal ? (
    rascunhos.length ? null : (
      <Placa viva titulo="Criar nota" fala={`Criar nota. ${A_MAO}`}>
        <Texto viva>{A_MAO}</Texto>
        <BotaoLink viva href="/nota?mao=1" icone="file-pen" texto="Preencher à mão" />
      </Placa>
    )
  ) : descarga ? (
    <>
      {descarga}
      <Aviso texto={viagem.erro} />
      <Aviso tom="aviso" titulo="A próxima Nota pode ser recusada" texto="Com este MDF-e aberto, a SEFAZ pode recusar outro do mesmo caminhão." />
    </>
  ) : soConvite ? null : semCertificado ? (
    <>
      <Placa viva titulo="Falta o certificado para a primeira Nota">
        <Texto viva>O certificado A1 é o arquivo que assina a Nota pelo seu CNPJ. Sem ele, a SEFAZ não aceita o envio.</Texto>
        <BotaoLink viva href="/documentos?ver=certificado" icone="upload" texto="Enviar o certificado" />
        <LinkTexto viva href="/documentos?ver=certificado&semArquivo=1" texto="Ainda não tenho certificado" />
        <LinkTexto viva href="/documentos?cpf=1" texto="Não tenho CNPJ" />
      </Placa>
      <Placa titulo="Até a primeira Nota">
        <LinhaDoTempo
          passos={[
            { titulo: 'Enviar o certificado', estado: 'agora' },
            { titulo: 'Testar o seu CNPJ no estado', sub: 'O app pergunta à SEFAZ se você já pode emitir.', estado: 'depois' },
            { titulo: 'Mandar a foto da DANFE', sub: 'É a folha que vem com a mercadoria.', estado: 'depois' },
            { titulo: 'Conferir e emitir', sub: 'Nada sai sem o seu toque.', estado: 'depois' },
          ]}
        />
      </Placa>
    </>
  ) : comecando ? (
    <Placa viva titulo="Falta pouco para a primeira Nota">
      <Texto viva>A Nota da Empresa usa os dados, o caminhão e o motorista que você cadastra uma vez só.</Texto>
      <BotaoLink viva href={comecando.href} icone="chevron-right" texto={comecando.texto} />
      <LinkTexto viva href="/nota?preparar=1" texto="Preparar Nota para autônomo" />
    </Placa>
  ) : pronta ? (
    <Placa
      viva
      titulo="Sua Nota está pronta para conferir"
      fala={`Sua Nota está pronta para conferir. ${pronta.valor_frete ? `${real(pronta.valor_frete)}, de` : 'De'} ${cidade(pronta.origem_municipio)} para ${cidade(pronta.destino_municipio)}. Ainda não é documento. Não saia com a carga antes de emitir.`}
    >
      {pronta.valor_frete ? <Text style={[e.valor, e.sobreMarca]}>{real(pronta.valor_frete)}</Text> : null}
      <Trajeto viva de={{ nome: cidade(pronta.origem_municipio), sub: pronta.remetente ?? undefined }} para={{ nome: cidade(pronta.destino_municipio) }} />
      <BotaoLink viva href={{ pathname: '/nota', params: { nome: pronta.name } }} icone="file-check" texto="Conferir a Nota" />
      <Texto viva>Ainda não é documento. Não saia com a carga antes de emitir.</Texto>
      <LinkTexto viva href="/nota" texto="Criar outra nota" />
    </Placa>
  ) : (
    <Placa viva titulo="Criar nota" fala={`Criar nota. ${COMECE}`}>
      <Texto viva>{COMECE}</Texto>
      <Botao e={botoes} viva icone="camera" texto="Tirar foto da DANFE" acao={fotografar} />
      <LinkTexto viva href="/nota" texto="Mandar de outro jeito" />
    </Placa>
  );

  if (!pronto && !largo) {
    return (
      <Tela>
        <Carregando oque="Buscando as suas Notas" demorou={agora}>
          {antes.avisos ? <View style={{ minHeight: antes.alturaDosAvisos }}><OssoLinhas n={antes.avisos} icone /></View> : null}
          <View style={{ minHeight: antes.alturaDoCartao }}>
            <Placa><OssoTitulo ouvir /><Osso l="92%" a={78} /><Bloco /><Osso l="60%" a={48} /></Placa>
          </View>
          <CartoesDeNota titulo="Últimas Notas"><OssoNotas n={3} /></CartoesDeNota>
          <Placa titulo="O que você precisa para emitir"><OssoLinhas n={4} icone /></Placa>
        </Carregando>
      </Tela>
    );
  }
  return (
    <Chegou><Tela>
      <Aviso texto={erro} />
      {/* Quem já tem cadastro de caminhoneiro não entra em equipe: dele, aqui, só o convite para dirigir. */}
      {para.posso ? <Convites convites={para.posso.caminho ? convites?.filter((c) => c.papel === 'Motorista') : convites} aoAceitar={(c) => (setEntrou(c.papel !== 'Motorista'), cadastroMudou(), refazer())} /> : null}
      <AindaNaoEmite posso={para.posso} />
      {entrou ? <Aviso tom="ok" texto="Você entrou na equipe." /> : null}
      {/* Com rascunho guardado, a faixa do topo (sem-sinal.tsx) já diz isto. */}
      {semSinal && !rascunhos.length ? <Aviso tom="aviso" texto="Sem sinal. A Nota que você preencher fica guardada neste aparelho e sobe quando o sinal voltar." /> : null}
      {noPainel ? <InicioDoPainel notas={notas} aberta={viagem.nota} pronta={pronta} preparar={semFrota} erro={erro} buscando={!pronto} /> : null}
      <Duas>
        <Coluna>
          {rascunhos.length ? (
            <Placa titulo={`${rascunhos.length} ${rascunhos.length > 1 ? 'rascunhos' : 'rascunho'} neste aparelho. Ainda não é documento.`}>
              <Texto>Não saia com a carga. Quando o sinal voltar, o app avisa para você conferir e tocar em Emitir.</Texto>
              {rascunhos.map(({ id, corpo }, i) => (
                <View key={id} style={{ gap: 14 }}>
                  <Trajeto de={{ nome: cidade(corpo.origem_municipio, corpo.origem_uf) }} para={{ nome: cidade(corpo.destino_municipio, corpo.destino_uf) }} />
                  <BotaoLink
                    secundario={i > 0 || !semSinal}
                    icone="pencil"
                    href={{ pathname: '/nota', params: { rascunho: id, ...(corpo.tac_documento ? { preparar: '1' } : {}) } }}
                    texto="Continuar preenchendo"
                  />
                </View>
              ))}
            </Placa>
          ) : null}
          <NoAparelho notas={noAparelho} />
          {avisos.length && !noPainel ? <View onLayout={medir('alturaDosAvisos')}><Lista>{avisos}</Lista></View> : null}
          {noPainel || !agora ? null : <View style={e.pilha} onLayout={medir('alturaDoCartao')}>{agora}</View>}
          {noPainel || noAparelho.length || ((semSinal || erro) && !notas) || (semCertificado && !notas?.length) ? null : (
            <View style={e.cartoes}>
              <CartoesDeNota titulo="Últimas Notas" ao_lado={notas?.length ? <LinkTexto href="/notas" texto="Ver todas" /> : null}>
                {notas?.slice(0, 3).map((n) => <LinhaNota key={n.name} nota={n} />)}
              </CartoesDeNota>
              {notas === undefined ? (
                <Carregando oque="Buscando as suas Notas"><OssoNotas n={3} /></Carregando>
              ) : ultima ? <Placa><LinhaLink key="repetir" icone="copy" titulo="Criar outra igual à última" sub={`${cidade(ultima.origem_municipio)} para ${cidade(ultima.destino_municipio)}`} acao={repetir} /></Placa> : notas.length ? null : <Placa><Texto apoio>Nenhuma nota ainda.</Texto></Placa>}
            </View>
          )}
        </Coluna>
        <Coluna estreita>
          {noPainel ? null : <EntradaDoFrete />}
          {semSinal ? (
            <Placa titulo="Sem sinal, dá para">
              <Lembretes itens={['Preencher e guardar rascunho', 'Abrir Nota autorizada']} />
              <Text role="heading" aria-level={2} style={e.tituloPlaca}>Só com sinal</Text>
              <Lembretes nao itens={['Ler a foto da DANFE', 'Emitir, cancelar e encerrar']} />
            </Placa>
          ) : null}
          {noPainel ? null : semSinal && !para.posso ? (
            <Placa><Lista>{contador}{ajuda}</Lista></Placa>
          ) : semCertificado ? (
            <Placa>
              {soConvite ? null : <Recolhido titulo="Entender a Nota" aberto={largo}>
                <Texto>A Nota tem dois documentos: o CT-e, do frete, e o MDF-e, da viagem. Você preenche uma vez e saem os dois.</Texto>
                <Cartoes docs={[['CT-e', 'Falta'], ['MDF-e', 'Falta']]} />
                <Texto apoio>Dentro da mesma cidade sai um só, a NFS-e. O app escolhe.</Texto>
              </Recolhido>}
              <Lista>{contador}{ajuda}</Lista>
            </Placa>
          ) : (
            <Placa titulo="O que você precisa para emitir">
              {/* Na Empresa, o certificado e os aparelhos ficam na tela dela. */}
              {naEmpresa ? (
                <Lista>
                  <LinhaLink icone="files" titulo="Empresa" sub="Certificado, frota e equipe" href="/empresa" />
                  {contador}
                  {ajuda}
                </Lista>
              ) : (
                <ParaEmitir de={para}>
                  {plano?.mostrar && plano.ligada ? <LinhaLink icone="receipt" {...linhaDoPlano(plano)} href="/plano" /> : null}
                  {contador}
                  {para.posso?.viagens ? <LinhaLink icone="truck" titulo="Viagens pela frota" sub="As Notas da Empresa em que você dirige" href="/viagens" /> : null}
                  {ajuda}
                </ParaEmitir>
              )}
            </Placa>
          )}
        </Coluna>
      </Duas>
    </Tela></Chegou>
  );
}
