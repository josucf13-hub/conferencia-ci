import { useCallback, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { useAndando } from '../../andando';
import { chamar } from '../../api';
import { Carregando, OssoLinhas, OssoPlaca, OssoTrajeto } from '../../carregando';
import { FormularioDaCnh, type Cnh } from '../../cnh';
import { Botao } from '../../componentes';
import { SuspensaoDaEntidade } from '../../entidade';
import { dia, doAnuncio, FECHADO, quando, quilometros, real, toneladas, type Carga, type FreteFechado } from '../../frete';
import type { NomeIcone } from '../../icones';
import { Bloqueios, MinhasDenuncias } from '../../moderacao';
import { Ouvir } from '../../ouvir';
import { Aviso, botoes, BotaoLink, Coluna, Dados, Duas, e, Lista, LinhaLink, LinkTexto, Placa, Recolhido, Selo, SeloDoFrete, Tela, Texto, Titulo, Trajeto, useLargo, Valor, type Tom } from '../../pecas';
import { oQuePede, terminou } from '../../pendencias';
import { semSinal } from '../../rascunho';
import type { Leitura } from '../../ponto';
import { useAoVoltar } from '../../reler';
import { SeletorDePapel } from '../../seletor-de-papel';
import { PAROU, abrirViagem, daVez, falta, metros, type Viagem } from '../../viagem';
import { porque } from '../../mensagem';

type Validacao = { nome: string; situacao: 'Falta' | 'Em conferência' | 'Em ordem' | 'Recusada'; texto: string };
type Cadastro = {
  papel: string;
  produtor?: boolean; // produtor rural com CPF (#123)
  apto: boolean;
  validacoes: Validacao[];
  nao_lidos?: number; // na central de avisos (#121)
  aviso?: string | null;
  cnh?: Cnh | null;
  entidade?: string | null;
  entidade_situacao?: string | null;
};
type Dinheiro = { soma: number; quantas: number; vence?: string; recebe: boolean };
type Agora = { viagem?: Viagem | null; carga?: Carga; fretes?: FreteFechado[]; dinheiro?: Dinheiro[] };

const TOM: Record<Validacao['situacao'], Tom> = { Falta: 'aviso', 'Em conferência': 'info', 'Em ordem': 'ok', Recusada: 'erro' };
// O mesmo aviso da tela da Viagem (viagem.tsx).
const NA_ESTRADA = ['A caminho da coleta', 'Em trânsito'];
const MOSTRA = 3; // pedidos no Início; o resto está em Meus Fretes

type Conta = { situacao: string; parcelas: { situacao: string; valor: number; vence_em?: string | null }[] };
/** O que falta receber e o que falta pagar, um de cada (a Transportadora tem os dois), sem o Frete cancelado, que se acerta por fora. */
const somar = (t: { a_receber?: Conta[]; a_pagar?: Conta[] }) =>
  [t.a_receber, t.a_pagar].flatMap((contas = [], i): Dinheiro[] => {
    // "A pagar" sem valor é a que ainda não tem conta: a do trecho não saiu (rota/frete/pagamento.py, _final).
    const abertas = contas.filter((f) => f.situacao !== 'Cancelado').flatMap((f) => f.parcelas).filter((p) => p.situacao !== 'Recebido' && (p.situacao !== 'A pagar' || !!p.valor));
    return abertas.length ? [{ recebe: i === 0, quantas: abertas.length, soma: abertas.reduce((n, p) => n + p.valor, 0), vence: abertas.flatMap((p) => p.vence_em ?? []).sort()[0] }] : [];
  });

/** Entrada do Frete (#92, #127): o que está acontecendo agora, o que pede ação e o caminho para o resto. */
export default function Frete() {
  const [tela, setTela] = useState<Cadastro>();
  const [agora, setAgora] = useState<Agora>(); // vazio até a primeira leitura
  const [erro, setErro] = useState<Error>();
  const largo = useLargo();

  const vez = useRef(0); // vale só a resposta do último pedido
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    // Cada placa é um extra: se uma não vier, a tela abre sem ela, ou fica com a que já estava.
    const buscar = <T,>(pedido: Promise<T>) => pedido.catch(() => undefined);
    try {
      const lido: Cadastro = await chamar('rota.frete.cadastro.entrar', {});
      if (minha !== vez.current) return;
      setTela(lido);
      setErro(undefined);
      const leva = lido.papel === 'Caminhoneiro';
      const [viagem, meus, contas] = await Promise.all([leva ? buscar(abrirViagem()) : null, buscar(chamar('rota.frete.contratacao.meus')), buscar(chamar('rota.frete.pagamento.meus'))]);
      const mural = leva && !viagem ? await buscar(chamar('rota.frete.carga.mural', { limite: 1 })) : undefined;
      if (minha !== vez.current) return;
      setAgora((antes) => ({
        viagem: viagem === undefined ? antes?.viagem : viagem, carga: Array.isArray(mural) ? mural[0] : antes?.carga,
        fretes: meus?.fretes ?? antes?.fretes, dinheiro: contas ? somar(contas) : antes?.dinheiro,
      }));
    } catch (motivo) {
      const copia = semSinal(motivo) ? await buscar(abrirViagem()) : undefined; // a Viagem abre da cópia do aparelho
      if (minha !== vez.current) return;
      setErro(motivo as Error);
      if (porque(motivo) === FECHADO) {
        setTela(undefined);
        setAgora(undefined);
      } else if (copia) setAgora((antes) => ({ ...antes, viagem: copia }));
    }
  }, []);
  const salvouACnh = (nova: Cadastro) => {
    setTela(nova);
    void ler(); // e a leitura que já estava a caminho, de antes dela, não vale mais
  };
  useAoVoltar(ler);

  // A cópia do aparelho pode ser do papel de Caminhoneiro, e quem está aqui agora, o Gestor (#122).
  const viagem = (!tela || tela.papel === 'Caminhoneiro') && agora?.viagem?.paradas?.length ? agora.viagem : undefined;
  const { aqui, andando } = useAndando(!!viagem && NA_ESTRADA.includes(viagem.situacao));
  // Andando fica só esta placa. Ela não muda de lugar na árvore: o Ouvir não pode calar no meio.
  const daViagem = !!viagem && <DaViagem key="viagem" v={viagem} aqui={aqui} andando={andando} />;

  // Quem só dirige ou só recebe não tem cadastro no Frete, e o servidor recusa a entrada: o que é dele abre daqui.
  // Sem sinal, serve o que está guardado no aparelho. Com o Frete desligado, só o aviso.
  if (!tela)
    return (
      <Tela>
        {!andando && <Titulo>Frete</Titulo>}
        {!erro && !andando && <Carregando oque="Buscando a sua Viagem e os seus Fretes"><OssoPlaca><OssoTrajeto /></OssoPlaca><OssoPlaca><OssoLinhas n={4} icone /></OssoPlaca></Carregando>}
        {!andando && <Aviso texto={erro ? porque(erro) : ''} />}
        {!andando && largo && !!erro && porque(erro) !== FECHADO && <SeletorDePapel />}
        {daViagem}
        {!andando && !!erro && porque(erro) !== FECHADO && (
          <>
            <Placa>
              <Lista>
                {!viagem && <LinhaLink icone="route" titulo="Minha Viagem" href="/frete/viagem" />}
                <LinhaLink icone="bell" titulo="Avisos" href="/frete/avisos" />
                <LinhaLink icone="truck" titulo="Dirijo para outra pessoa ou Empresa" href="/frete/motorista" />
                <LinhaLink icone="file-check" titulo="Entregas para receber" href="/frete/entrega" />
              </Lista>
            </Placa>
            <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />
          </>
        )}
      </Tela>
    );

  const { papel, validacoes } = tela;
  const leva = papel === 'Caminhoneiro';
  const carga = viagem || !leva ? undefined : agora?.carga;
  const dinheiro = agora?.dinheiro ?? [];
  const pedem = (agora?.fretes ?? []).flatMap((f) => (f.name === viagem?.frete ? [] : [{ f, pede: oQuePede(f) }])).filter((x) => x.pede);
  const atribui = (agora?.fretes ?? []).some((f) => f.lado === 'Contratado' && ['A atribuir', 'Aguardando Motorista'].includes(f.viagem ?? '') && !terminou(f));
  const emCurso = (agora?.fretes ?? []).filter((f) => !terminou(f) && f.situacao !== 'Convidado').length;
  const faltaDocumento = validacoes.some((v) => v.nome !== 'CNH' && v.situacao !== 'Em ordem');
  const cnhEmOrdem = validacoes.some((v) => v.nome === 'CNH' && v.situacao === 'Em ordem');

  const linhas: [NomeIcone, string, string, boolean][] = [
    ['route', 'Minha Viagem', '/frete/viagem', leva && !viagem],
    ['search', 'Mural de Cargas', '/frete/mural', !carga],
    ['package', 'Minhas Cargas', '/frete/minhas', !leva],
    ['files', 'Meus Fretes', '/frete/fretes', true],
    ['users', 'Atribuir Frete', '/frete/atribuir', atribui],
    ['banknote', 'Pagamentos', '/frete/pagamentos', !dinheiro.length],
    ['bell', tela.nao_lidos ? `Avisos (${tela.nao_lidos} por ler)` : 'Avisos', '/frete/avisos', true],
  ];
  const outras: [NomeIcone, string, string, boolean][] = [
    ['calendar', 'Contratos por período', '/frete/contratos', true],
    ['flag', 'Reputação', '/frete/reputacao', papel !== 'Operador'], // pela Empresa, quem avalia e contesta é o Gestor (#120)
    ['plus', 'Registrar um Frete fechado fora do app', '/frete/externo', leva],
    ['receipt', 'Resumo do mês', '/frete/resumo', leva],
    ['map-pin', 'Localização no trajeto', '/frete/localizacao', leva],
    ['users', 'Pagar o plano de Caminhoneiros', '/frete/patrocinio', papel === 'Gestor' && !tela.produtor],
    ['truck', 'Dirijo para outra pessoa ou Empresa', '/frete/motorista', true],
    ['file-check', 'Entregas para receber', '/frete/entrega', true],
  ];
  const lista = (itens: typeof linhas) => (
    <Lista>{itens.filter(([, , , mostra]) => mostra).map(([icone, titulo, href]) => <LinhaLink key={href} icone={icone} titulo={titulo} href={href as '/frete/mural'} />)}</Lista>
  );

  const placas = [
    daViagem,
    !!pedem.length && (
      <Placa key="pedem" titulo="Precisa de você agora">
        <Lista>
          {pedem.slice(0, MOSTRA).map(({ f, pede }) => <LinhaLink key={f.name} icone="octagon-alert" tom="aviso" titulo={f.rota} sub={pede!.texto} href={pede!.destino} />)}
        </Lista>
        {pedem.length > MOSTRA && <Texto apoio>{`E mais ${pedem.length - MOSTRA} em Meus Fretes.`}</Texto>}
      </Placa>
    ),
    !!carga && <DoMural key="carga" c={carga} />,
  ].filter(Boolean);
  const doDinheiro = dinheiro.map((d) => <DoDinheiro key={String(d.recebe)} d={d} dois={dinheiro.length > 1} />);

  const some = andando && { display: 'none' as const }; // escondido, e não desmontado: o que está digitado na CNH fica
  return (
    <Tela>
      <View style={[e.pilha, some]}>
        <Titulo>Frete</Titulo>
        {largo && <SeletorDePapel />}
        <Aviso texto={erro ? porque(erro) : ''} />
        <Bloqueios />
      </View>
      <Duas>
        <Coluna>
          {!andando && !tela.apto && !!validacoes.length && ( // sem validação, quem explica é o aviso (produtor rural, #123)
            <Aviso tom="aviso" titulo="Você ainda não pode trabalhar no Frete." texto="Veja em Seu cadastro o que falta." />
          )}
          {!andando && !!tela.aviso && <Aviso tom="aviso" texto={tela.aviso} />}
          {!leva && tela.apto && <BotaoLink href="/frete/publicar" texto="Publicar uma Carga" icone="plus" />}
          {/* No celular o dinheiro vem logo depois da primeira placa (docs/telas.md); no computador, na coluna do lado. */}
          {andando ? [daViagem] : largo ? placas : [placas[0], ...doDinheiro, ...placas.slice(1)]}
          {!andando && <Placa>{lista(linhas)}</Placa>}
        </Coluna>
        <Coluna estreita>
          <View style={[e.pilha, some]}>
            {largo && doDinheiro}
            {!leva && !!emCurso && <Placa titulo="Hoje"><Dados linhas={[['Fretes em curso', String(emCurso)], ['Precisam de você', String(pedem.length)]]} /></Placa>}
            <Placa titulo="Seu cadastro">
              {tela.apto && <Aviso tom="ok" texto="Seu cadastro está em ordem para o Frete." />}
              {!!validacoes.length && (
                <Lista>
                  {validacoes.map((v) => (
                    <View key={v.nome} style={{ gap: 6 }}>
                      <View style={e.entre}>
                        <Texto>{v.nome}</Texto>
                        <Selo texto={v.situacao} tom={TOM[v.situacao]} />
                      </View>
                      {v.situacao !== 'Em ordem' && <Texto apoio>{v.texto}</Texto>}
                    </View>
                  ))}
                </Lista>
              )}
              {faltaDocumento && <BotaoLink secundario href="/documentos" texto="Abrir Documentos" icone="id-card" />}
              {leva && (
                <Texto apoio>
                  {tela.entidade
                    ? `Entidade: ${tela.entidade}${tela.entidade_situacao ? ` (${tela.entidade_situacao})` : ''}. Ela só muda os benefícios: não impede você de trabalhar.`
                    : 'Sem Entidade. Você trabalha do mesmo jeito.'}
                </Texto>
              )}
              {/* Também para quem virou Empresa com a suspensão aberta: o prazo do recurso segue. */}
              {tela.entidade_situacao === 'Suspenso' && <SuspensaoDaEntidade />}
              {/* Um botão cheio por tela: com Viagem ou Carga em cima, o formulário espera o toque. */}
              {leva && !!agora && (
                <Recolhido titulo="CNH" aberto={!cnhEmOrdem && !viagem && !carga}>
                  <View><FormularioDaCnh cnh={tela.cnh} emOrdem={cnhEmOrdem} depois={salvouACnh} /></View>
                </Recolhido>
              )}
            </Placa>
            <Placa titulo="Mais no Frete">{lista(outras)}</Placa>
            <MinhasDenuncias />
          </View>
        </Coluna>
      </Duas>
    </Tela>
  );
}

const vence = (em: string) => {
  const hoje = new Date();
  const dele = new Date(em.replace(' ', 'T'));
  return dele.toDateString() === hoje.toDateString() ? 'A primeira vence hoje.' : dele < hoje ? `A primeira venceu em ${dia(em)}.` : `A primeira vence em ${dia(em)}.`;
};

/** Quanto falta de um lado, e quando vence. Com os dois lados na tela, cada link diz o dele. */
const DoDinheiro = ({ d, dois }: { d: Dinheiro; dois: boolean }) => (
  <Placa titulo={d.recebe ? 'A receber' : 'Falta pagar'}>
    <Valor>{real(d.soma)}</Valor>
    <Texto apoio>{`${d.quantas === 1 ? 'Em 1 parcela' : `Em ${d.quantas} parcelas`}.${d.vence ? ` ${vence(d.vence)}` : ''}`}</Texto>
    <BotaoLink secundario href="/frete/pagamentos" texto={!dois ? 'Pagamentos' : d.recebe ? 'Pagamentos a receber' : 'Pagamentos a fazer'} icone="banknote" />
  </Placa>
);

/** A Viagem de agora: a próxima Parada, até quando, o que segura o caminhão e um botão. Andando, só o que se lê de relance e o Ouvir. */
function DaViagem({ v, aqui, andando }: { v: Viagem; aqui?: Leitura; andando: boolean }) {
  const p = daVez(v);
  const [de, para] = [v.paradas[0], v.paradas.at(-1)!];
  const parada = v.situacao === 'Interrompida';
  const segura = parada ? PAROU : p && falta(v, p);
  const titulo = p ? `${p.tipo} em ${p.municipio}/${p.uf}` : 'Viagem entregue';
  const longe = aqui && p?.situacao === 'Pendente' && p.latitude && p.longitude ? metros(aqui, { latitude: p.latitude, longitude: p.longitude }) : undefined;
  const linhas = !p || parada ? [] : p.situacao === 'Chegou' ? ['Chegada registrada.'] : [
    `Chegue até ${quando(p.janela_fim)}.`,
    // Em quilômetros inteiros: a frase que muda cala o Ouvir.
    ...(longe === undefined ? [] : [longe < 1500 ? 'Falta menos de 2 km em linha reta.' : `Faltam ${quilometros(Math.round(longe / 1000))} em linha reta.`]),
  ];
  const fala = [`${titulo}.`, ...linhas, !andando && segura].filter(Boolean).join(' ');
  return (
    <Placa viva>
      {/* Andando, o Ouvir desce, e o nome da cidade cabe em 3 linhas. */}
      <View style={andando ? { gap: 18 } : e.comOuvir}>
        <Text role="heading" aria-level={2} style={[e.tituloPlaca, e.tituloViva, e.sobreMarca, !andando && e.encolhe]}>{titulo}</Text>
        <Ouvir texto={fala} />
      </View>
      {!andando && <SeloDoFrete situacao={v.situacao} />}
      {linhas.map((l) => <Text key={l} style={[andando ? e.tituloPlaca : e.texto, e.sobreMarca]}>{l}</Text>)}
      {!andando && (
        <>
          <Trajeto viva de={{ nome: `${de.municipio}/${de.uf}` }} para={{ nome: `${para.municipio}/${para.uf}` }} />
          {!!segura && <Aviso tom={parada ? 'erro' : 'aviso'} texto={segura} />}
          <BotaoLink viva href="/frete/viagem" texto="Minha Viagem" icone="route" />
        </>
      )}
    </Placa>
  );
}

/** Sem Viagem, a Carga vem antes de tudo: a primeira do Mural, com o valor. */
function DoMural({ c }: { c: Carga }) {
  const [valor, imposto] = doAnuncio(c);
  const coleta = `Coleta até ${quando(c.coleta_fim)}`;
  const carga = `${toneladas(c.peso_kg)} de ${c.produto}`;
  return (
    <Placa viva>
      <View style={e.comOuvir}>
        <View style={e.encolhe}>
          <Valor viva>{valor}</Valor>
          <Texto viva apoio>{imposto}</Texto>
        </View>
        <Ouvir texto={`${valor}. ${c.origem} para ${c.destino}. ${carga}. ${coleta}.`} />
      </View>
      <View style={e.entre}>
        {/* Na que aceita dividir o caminhão, o piso se confere na viagem inteira, e não nesta Carga. */}
        {!c.aceita_dividir && <Selo texto="Piso conferido" tom="ok" icone="shield-check" />}
        <Texto viva>{coleta}</Texto>
      </View>
      <Trajeto viva de={{ nome: c.origem }} para={{ nome: c.destino, sub: carga }} />
      <BotaoLink viva href={{ pathname: '/frete/carga', params: { c: c.name } }} texto="Ver esta Carga" icone="package" />
      <LinkTexto viva href="/frete/mural" texto="Mural de Cargas" />
    </Placa>
  );
}
