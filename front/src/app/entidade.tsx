// O admin de uma Entidade (#118): convite, termo da rede e os três assuntos dela: Indicadores, Membros e Rede. API em
// rota/frete/entidade.py. Aqui nunca aparece Carga, Frete, Ocorrência nem Nota: das Entidades de baixo, só números.
import { useCallback, useRef, useState, type ReactNode } from 'react';
import { Platform, Share, StyleSheet, Text, View } from 'react-native';

import { chamar } from '../api';
import { Carregando, OssoDados, OssoLinhas, OssoPlaca } from '../carregando';
import { Botao, Campo, Escolha, useAcao } from '../componentes';
import { FECHADO, quando } from '../frete';
import { Icone } from '../icone';
import { Aviso, botoes, Coluna, Dados, daEscolha, documento, Duas, e, LinkTexto, Lista, Placa, Recolhido, Situacao, Tela, Texto, Titulo, useLargo } from '../pecas';
import { semSinal } from '../rascunho';
import { useAoVoltar } from '../reler';
import { cor, raio } from '../tema';

const API = 'rota.frete.entidade.';
type Minhas = { convites: { name: string; entidade: string }[]; entidades: string[] };
type Membro = { name: string; nome: string; cpf: string; caminho: string; situacao?: string | null; desde?: string | null };
type Numeros = { caminhoneiros: number | null; empresas: number | null; cargas: number | null; fretes: number | null };
type Abaixo = { entidade: string; nivel: number; percentual: number; recebe: boolean; termo: boolean; admin: boolean; membros: number | null };
type Painel = {
  entidade: string;
  termo?: { versao: string; itens: string[] };
  raiz: boolean; cnta: boolean; link: string; percentual: number; teto: number | null; recebe: boolean; cria_abaixo: boolean;
  rede: Abaixo[]; membros: Membro[]; empresas: { razao_social: string; cnpj: string }[]; motivos: string[];
  indicadores: { mes: string; minimo: number; entidade: Numeros; abaixo: Numeros | null };
};
// O servidor esconde o número com menos de `minimo` pessoas ou Empresas atrás dele: as Cargas se contam pelas Empresas que
// publicaram, e os Fretes, pelos Caminhoneiros que fecharam (_contar). Zero e poucos saem iguais.
const NUMEROS: [keyof Numeros, string, (minimo: number) => string][] = [
  ['caminhoneiros', 'Caminhoneiros hoje', (n) => `São menos de ${n} Caminhoneiros`],
  ['empresas', 'Empresas hoje', (n) => `São menos de ${n} Empresas`],
  ['cargas', 'Cargas publicadas no mês', (n) => `Menos de ${n} Empresas publicaram`],
  ['fretes', 'Fretes fechados no mês', (n) => `Menos de ${n} Caminhoneiros fecharam`],
];
const NOVA = { nome: '', cnpj: '', cpf: '', email: '' };

export default function Entidade() {
  const [minhas, setMinhas] = useState<Minhas>();
  const [painel, setPainel] = useState<Painel>();
  const [aviso, setAviso] = useState('');
  const { erro, ocupado, agir, calado } = useAcao();

  const vez = useRef(0); // cada leitura ou resposta nova invalida a leitura que ainda não chegou
  const aberta = useRef<string>(undefined);
  /** Abre `qual`, ou a que já estava aberta, ou a última. */
  const abrir = useCallback(async (buscar: () => Promise<Minhas>, qual?: string) => {
    const minha = ++vez.current;
    const vale = () => minha === vez.current;
    try {
      const novas = await buscar();
      if (!vale()) return;
      setMinhas(novas);
      const entidade = [qual, aberta.current].find((x) => x && novas.entidades.includes(x)) ?? novas.entidades.at(-1);
      if (!entidade) return setPainel(undefined); // quem deixou de administrar não fica com os membros na tela
      const lido: Painel = await chamar(`${API}painel?entidade=${encodeURIComponent(entidade)}`);
      if (!vale()) return;
      aberta.current = entidade;
      setPainel(lido);
    } catch (motivo) {
      if (vale()) throw motivo;
    }
  }, []);
  const ler = useCallback((qual?: string) => abrir(() => chamar(`${API}minhas`).catch((motivo) => {
    if (!semSinal(motivo)) setPainel(undefined); // o servidor recusou: nada do que estava aqui vale
    throw motivo;
  }), qual), [abrir]);
  useAoVoltar(useCallback(() => calado(() => ler()), [calado, ler]));
  const fazer: Fazer = async (acao, dados, ok = 'Pronto.') => {
    let deu = false;
    await agir(async () => {
      setAviso('');
      const novo = await chamar(API + acao, { entidade: painel?.entidade, ...dados });
      vez.current++;
      setPainel(novo);
      setAviso(ok);
      deu = true;
    });
    return deu;
  };
  const convites = minhas?.convites ?? [];
  const aberto = painel && !painel.termo ? painel : undefined;

  if (erro === FECHADO)
    return (
      <Tela>
        <Titulo>Entidade</Titulo>
        <Aviso texto={erro} />
      </Tela>
    );
  return (
    <Tela>
      <View style={{ gap: 6 }}>
        <Titulo>{painel?.entidade ?? 'Entidade'}</Titulo>
        {!!aberto && <Texto apoio>Você vê cadastros e totais. Os Fretes são de quem fechou.</Texto>}
      </View>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={erro ? '' : aviso} />
      {!minhas && !erro && <Carregando oque="Buscando a sua Entidade"><OssoPlaca><OssoDados n={4} /></OssoPlaca><OssoPlaca><OssoLinhas n={3} /></OssoPlaca></Carregando>}
      {!painel && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(() => ler())} />}
      {convites.map((c, i) => (
        <Placa key={c.name} viva={i === 0} titulo="Convite">
          <Texto viva={i === 0}>{`Você foi convidado para administrar ${c.entidade}.`}</Texto>
          <Botao e={botoes} viva={i === 0} secundario={i > 0} texto={`Aceitar o convite de ${c.entidade}`} ocupado={ocupado} acao={() => agir(() => abrir(() => chamar(`${API}aceitar`, { convite: c.name }), c.entidade))} />
        </Placa>
      ))}
      {!!minhas && !convites.length && !minhas.entidades.length && (
        <Placa titulo="Você não administra nenhuma Entidade">
          <Texto>Peça o convite com o seu CPF e o e-mail que você usa para entrar.</Texto>
        </Placa>
      )}
      {!!painel && (minhas?.entidades.length ?? 0) > 1 && (
        <Escolha e={daEscolha} rotulo="Entidade" opcoes={Object.fromEntries(minhas!.entidades.map((x) => [x, x]))} valor={painel.entidade} mudar={(x) => (setAviso(''), agir(() => ler(x)))} />
      )}

      {!!painel?.termo && (
        <Placa titulo="Termo da rede">
          <Texto>Leia e aceite para ver os membros e os números. Sem o termo, a Entidade só vale como origem.</Texto>
          {painel.termo.itens.map((t, i) => <Texto key={t}>{`${i + 1}. ${t}`}</Texto>)}
          <Texto apoio>{`Versão ${painel.termo.versao}`}</Texto>
          <Botao e={botoes} secundario={!!convites.length} texto="Aceitar o termo da rede" ocupado={ocupado} acao={() => fazer('aceitar_termo', { versao: painel.termo?.versao }, 'Termo aceito.')} />
        </Placa>
      )}

      {!!aberto && (
        <>
          <Pedidos p={aberto} ocupado={ocupado} fazer={fazer} />
          <Indicadores i={aberto.indicadores} />
          <Duas>
            <Coluna>
              <Membros key={aberto.entidade} p={aberto} ocupado={ocupado} fazer={fazer} />
            </Coluna>
            <Coluna estreita>
              <OSeuLink link={aberto.link} principal={!convites.length} agir={agir} avisar={setAviso} />
              <Rede key={aberto.entidade} p={aberto} ocupado={ocupado} fazer={fazer} />
            </Coluna>
          </Duas>
        </>
      )}
    </Tela>
  );
}

/** Diz se deu certo: o que foi digitado só some depois do sim do servidor. */
type Fazer = (acao: string, dados: Record<string, unknown>, ok?: string) => Promise<boolean>;
type Parte = { p: Painel; ocupado: boolean; fazer: Fazer };

/** Os totais do último mês fechado. O número escondido diz o porquê, e nunca vira zero. */
function Indicadores({ i }: { i: Painel['indicadores'] }) {
  const largo = useLargo();
  const grupo = (titulo: string, n: Numeros) => (
    <View role="region" aria-label={titulo} style={{ gap: 10 }}>
      <Text role="heading" aria-level={3} style={e.forte}>{titulo}</Text>
      <View style={largo && estilo.lado}>
        {NUMEROS.map(([campo, rotulo, porque], x) => (
          <View key={campo} style={largo ? estilo.numero : [estilo.linha, x > 0 && e.fio]}>
            <Texto apoio>{rotulo}</Texto>
            {n[campo] === null ? (
              <>
                <View style={estilo.escondido}>
                  <Icone nome="eye-off" tamanho={22} cor={cor.tinta2} />
                  <Text style={e.forte}>Escondido</Text>
                </View>
                <Texto apoio>{porque(i.minimo)}</Texto>
              </>
            ) : (
              <Text style={e.tituloPlaca}>{`cerca de ${n[campo]}`}</Text>
            )}
          </View>
        ))}
      </View>
    </View>
  );
  return (
    <Placa titulo="Indicadores">
      <Texto apoio>{`Cargas e Fretes são de ${i.mes}, o último mês fechado. Tudo arredondado de ${i.minimo} em ${i.minimo}. Com menos de ${i.minimo} pessoas ou Empresas atrás, o número não aparece, para não apontar ninguém.`}</Texto>
      {grupo('Desta Entidade', i.entidade)}
      {!!i.abaixo && grupo('Das Entidades abaixo', i.abaixo)}
    </Placa>
  );
}

/** No navegador, copia; no celular, abre a folha de mandar. Sem nenhum dos dois, o link fica para copiar à mão. */
function OSeuLink({ link, principal, agir, avisar }: { link: string; principal: boolean; agir: (acao: () => Promise<unknown>) => Promise<void>; avisar: (texto: string) => void }) {
  const area = (globalThis.navigator as Navigator | undefined)?.clipboard;
  const copiar = async () => {
    avisar('');
    await area!.writeText(link);
    avisar('Link copiado.');
  };
  return (
    <Placa titulo="O seu link">
      <Texto>Mande a Caminhoneiros e Empresas. Quem abre ainda decide se quer entrar.</Texto>
      <Text selectable style={[e.texto, estilo.link]}>{link}</Text>
      {area ? <Botao e={botoes} secundario={!principal} icone="copy" texto="Copiar o link" acao={() => agir(copiar)} />
        : Platform.OS !== 'web' && <Botao e={botoes} secundario={!principal} icone="share-2" texto="Mandar o link" acao={() => agir(() => Share.share({ message: link }))} />}
    </Placa>
  );
}

const HORAS = 48; // entidade.py, HORAS_DA_APROVACAO
/** 48 horas depois do pedido, na hora do servidor: a conta é feita em UTC para o fuso do aparelho não entrar nela. */
const prazo = (desde: string) => quando(new Date(Date.parse(`${desde.slice(0, 19).replace(' ', 'T')}Z`) + HORAS * 3_600_000).toISOString());

/** Quem espera a resposta da Entidade: vem antes de tudo. */
function Pedidos({ p, ocupado, fazer }: Parte) {
  const pedidos = p.membros.filter((m) => !m.situacao);
  if (!pedidos.length) return null;
  return (
    <Placa titulo={pedidos.length === 1 ? '1 pedido espera você' : `${pedidos.length} pedidos esperam você`}>
      <Texto>A aprovação libera os benefícios da Entidade. Sem ela, a pessoa trabalha do mesmo jeito.</Texto>
      <Lista>{pedidos.map((m) => <UmMembro key={m.name} m={m} ocupado={ocupado} fazer={fazer} />)}</Lista>
    </Placa>
  );
}

const PAGINA = 10;
const semAcento = (texto: string) => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

function Membros({ p, ocupado, fazer }: Parte) {
  const [suspendendo, setSuspendendo] = useState(''); // um formulário por vez
  const [busca, setBusca] = useState('');
  const [ate, setAte] = useState(PAGINA);
  const membros = p.membros.filter((m) => m.situacao);
  const achados = membros.filter((m) => semAcento(m.nome).includes(semAcento(busca.trim())));
  return (
    <Placa titulo="Membros">
      <Texto>{`A sua resposta só muda os benefícios da Entidade. Ninguém deixa de trabalhar por causa dela. Sem resposta em ${HORAS} horas, o pedido é aprovado sozinho.`}</Texto>
      {membros.length > PAGINA && <Campo e={botoes} rotulo="Buscar pelo nome" valor={busca} mudar={(v) => (setBusca(v), setAte(PAGINA))} />}
      {!!membros.length && !achados.length && <Texto>Ninguém com esse nome. Confira ou limpe a busca.</Texto>}
      {achados.length ? (
        <Lista>
          {achados.slice(0, ate).map((m) => (
            <UmMembro key={m.name} m={m} ocupado={ocupado} fazer={fazer} suspender={() => setSuspendendo(m.name)}>
              {suspendendo === m.name && m.situacao === 'Aprovado' && <Suspender m={m} motivos={p.motivos} ocupado={ocupado} fazer={fazer} fechar={() => setSuspendendo('')} />}
            </UmMembro>
          ))}
        </Lista>
      ) : !membros.length && (
        <Texto>{p.membros.length ? 'Ninguém com resposta ainda. Os pedidos estão no começo desta tela.' : 'Nenhum Caminhoneiro ainda. Quem entrar pelo seu link aparece aqui.'}</Texto>
      )}
      {achados.length > ate && <Botao e={botoes} secundario texto={`Ver mais ${achados.length - ate === 1 ? '1 membro' : `${Math.min(PAGINA, achados.length - ate)} membros`}`} acao={() => setAte(ate + PAGINA)} />}
      {!!p.empresas.length && (
        <Recolhido nivel={3} titulo={`Empresas (${p.empresas.length})`}>
          <Lista>
            {p.empresas.map((x) => (
              <View key={x.cnpj}>
                <Text style={e.forte}>{x.razao_social}</Text>
                <Texto apoio>{`CNPJ ${documento(x.cnpj)}`}</Texto>
              </View>
            ))}
          </Lista>
        </Recolhido>
      )}
      <Texto apoio>Fazer parte de uma Entidade é dado sensível pela LGPD. Use esta lista só para cuidar dos benefícios.</Texto>
      <LinkTexto href={{ pathname: '/frete/patrocinio', params: { entidade: p.entidade } }} texto="Pagar o plano de membros" />
    </Placa>
  );
}

// Os benefícios com as cores do Frete: em dia, parados, recusados e esperando resposta.
const DOS_BENEFICIOS: Record<string, string> = { Aprovado: 'Concluído', Suspenso: 'Interrompida', Recusado: 'Recusada' };
const EMITE: Record<string, string> = { 'Certificado próprio': ', emite com CNPJ', CNTA: ', emite com CPF' };

function UmMembro({ m, ocupado, fazer, suspender, children }: { m: Membro; ocupado: boolean; fazer: Fazer; suspender?: () => void; children?: ReactNode }) {
  const botao = (texto: string, acao: () => void, nome = `${texto} ${m.nome}`) => <Botao e={pequeno} secundario texto={texto} nome={nome} acao={acao} ocupado={ocupado} />;
  return (
    <View role="article" aria-label={m.nome} style={{ gap: 14 }}>
      <View style={e.entre}>
        <View style={[e.divideLinha, { gap: 4 }]}>
          <Text style={e.forte}>{m.nome}</Text>
          <Texto apoio>{`CPF ${m.cpf}${EMITE[m.caminho] ?? ''}${m.desde ? `, desde ${quando(m.desde)}` : ''}`}</Texto>
          <Situacao situacao={DOS_BENEFICIOS[m.situacao ?? ''] ?? 'Convidado'} texto={`Benefícios: ${m.situacao || 'esperando a sua resposta'}`} />
          {!m.situacao && !!m.desde && <Texto apoio>{`Sem resposta até ${prazo(m.desde)}, é aprovado sozinho.`}</Texto>}
        </View>
        <View style={estilo.acoes}>
          {m.situacao === 'Suspenso' && botao('Retirar a suspensão', () => fazer('retirar_suspensao', { membro: m.name }, 'Suspensão retirada.'), `Retirar a suspensão de ${m.nome}`)}
          {(!m.situacao || m.situacao === 'Recusado') && botao('Aprovar', () => fazer('responder', { membro: m.name, aprovar: 1 }, 'Benefícios aprovados.'))}
          {!m.situacao && botao('Recusar', () => fazer('responder', { membro: m.name, aprovar: 0 }, 'Benefícios recusados.'))}
          {m.situacao === 'Aprovado' && !!suspender && !children && botao('Suspender', suspender)}
        </View>
      </View>
      {children}
    </View>
  );
}

function Suspender({ m, motivos, ocupado, fazer, fechar }: { m: Membro; motivos: string[]; ocupado: boolean; fazer: Fazer; fechar: () => void }) {
  const [motivo, setMotivo] = useState('');
  const [descricao, setDescricao] = useState('');
  return (
    <View style={{ gap: 14 }}>
      <Escolha e={daEscolha} rotulo="Motivo" opcoes={Object.fromEntries(motivos.map((x) => [x, x]))} valor={motivo} mudar={setMotivo} />
      <Campo e={botoes} rotulo="O que aconteceu (a pessoa lê este texto)" valor={descricao} mudar={setDescricao} linhas />
      <Texto apoio>Corta só os benefícios desta Entidade. A pessoa é avisada na hora e pode recorrer à plataforma em 7 dias.</Texto>
      <Botao e={botoes} secundario texto="Suspender os benefícios" ocupado={ocupado} acao={() => fazer('suspender', { membro: m.name, motivo, descricao }, 'Benefícios suspensos.').then((deu) => deu && fechar())} />
      <Botao e={botoes} secundario texto="Voltar sem suspender" ocupado={ocupado} acao={fechar} />
    </View>
  );
}

const porCento = (n: number) => `${n.toLocaleString('pt-BR')}%`;
function Rede({ p, ocupado, fazer }: Parte) {
  const [nova, setNova] = useState(NOVA);
  const divide = p.raiz && !p.cnta;
  return (
    <Placa titulo="Rede">
      <Texto>
        {p.cnta
          ? 'Repasse: 0%. Na cadeia da CNTA ele fica em zero até o parecer jurídico.'
          : `Repasse desta Entidade: ${porCento(p.percentual)}. ${p.recebe ? 'Ela já recebe.' : 'Ela ainda não recebe: falta a plataforma conferir a subconta.'}${p.teto === null ? '' : ` Teto da rede, somando os níveis: ${porCento(p.teto)}.`}`}
      </Texto>
      {divide && <Percentual nome={p.entidade} atual={p.percentual} ocupado={ocupado} fazer={fazer} />}
      {!p.rede.length && p.cria_abaixo && <Texto>Nenhuma Entidade abaixo da sua. Crie a primeira e convide quem vai administrar.</Texto>}
      {!!p.rede.length && (
        <Lista>
          {p.rede.map((r) => {
            const falta = !r.admin ? 'Falta o admin aceitar o convite' : !r.termo ? 'Falta aceitar o termo da rede' : '';
            return (
              <View key={r.entidade} role="article" aria-label={r.entidade} style={{ gap: 8 }}>
                <View>
                  <Text style={e.forte}>{r.entidade}</Text>
                  <Texto apoio>{r.nivel === 1 ? 'Logo abaixo da sua' : 'Dois níveis abaixo da sua'}</Texto>
                </View>
                <Situacao situacao={falta ? 'Convidado' : 'Concluído'} texto={falta || 'Ativa'} />
                <Dados linhas={[['Caminhoneiros', r.membros === null ? `menos de ${p.indicadores.minimo}` : `cerca de ${r.membros}`], ['Repasse', `${porCento(r.percentual)}${r.recebe ? '' : ', que sobe até ela poder receber'}`]]} />
                {divide && <Percentual nome={r.entidade} atual={r.percentual} ocupado={ocupado} fazer={fazer} />}
              </View>
            );
          })}
        </Lista>
      )}
      {p.cria_abaixo && (
        <Recolhido nivel={3} titulo="Criar Entidade abaixo">
          <Campo e={botoes} rotulo="Nome da Entidade" valor={nova.nome} mudar={(nome) => setNova({ ...nova, nome })} />
          <Campo e={botoes} rotulo="CNPJ da Entidade" formato="cnpj" valor={nova.cnpj} mudar={(cnpj) => setNova({ ...nova, cnpj })} />
          <Campo e={botoes} rotulo="CPF de quem vai administrar" formato="cpf" valor={nova.cpf} mudar={(cpf) => setNova({ ...nova, cpf })} />
          <Campo e={botoes} rotulo="E-mail de quem vai administrar" valor={nova.email} mudar={(email) => setNova({ ...nova, email })} keyboardType="email-address" />
          <Botao e={botoes} secundario texto="Criar e convidar" ocupado={ocupado} acao={() => fazer('criar_abaixo', nova, 'Entidade criada. O convite foi por e-mail.').then((deu) => deu && setNova(NOVA))} />
        </Recolhido>
      )}
    </Placa>
  );
}

function Percentual({ nome, atual, ocupado, fazer }: { nome: string; atual: number; ocupado: boolean; fazer: Fazer }) {
  const [valor, setValor] = useState(String(atual).replace('.', ','));
  return (
    <Recolhido titulo={`Mudar o repasse de ${nome}`}>
      <Campo e={botoes} rotulo={`Repasse de ${nome} (%)`} formato="percentual" valor={valor} mudar={setValor} />
      <Botao e={botoes} secundario texto={`Salvar o repasse de ${nome}`} ocupado={ocupado} acao={() => fazer('definir_percentual', { entidade: nome, percentual: valor.replace(',', '.') }, 'Repasse salvo. Vale na próxima cobrança.')} />
    </Recolhido>
  );
}

const pequeno = { ...botoes, botaoSecundario: [botoes.botaoSecundario, { minHeight: 48, paddingHorizontal: 16, paddingVertical: 8 }] };
const estilo = StyleSheet.create({
  lado: { flexDirection: 'row', gap: 24 },
  numero: { flex: 1, minWidth: 0, gap: 2 },
  linha: { gap: 2, paddingVertical: 10 },
  escondido: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  acoes: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  link: { borderRadius: raio.campo, backgroundColor: cor.placa2, paddingHorizontal: 16, paddingVertical: 12 },
});
