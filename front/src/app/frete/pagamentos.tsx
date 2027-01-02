// A pagar e a receber (#104): cada parcela dos Fretes, "Recebi" e "Não recebi" de quem recebe, a conta dele e o comprovante
// da Empresa. O dinheiro não passa pelo app. API: rota.frete.pagamento. "Recebi" vale sem sinal: fica guardado no aparelho.
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState, type ComponentRef } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { escolherArquivo } from '../../arquivo';
import { Bloco, Carregando, OssoDados, OssoPlaca } from '../../carregando';
import { compartilhar } from '../../compartilhar';
import { Botao, Campo, Escolha, Resumo, useAcao } from '../../componentes';
import { EstadiasDevidas, type EstadiaDevida } from '../../estadia';
import { dia, FECHADO, quando, real } from '../../frete';
import { Aviso, botoes, Coluna, daEscolha, Duas, e, Lista, Placa, Recolhido, Selo, Situacao, Tela, Texto, Titulo, Valor, Vazio } from '../../pecas';
import { doRegistro, marca, pendentes, semSinal, subir, type RegistroGuardado } from '../../rascunho';
import { guardar, listar, remover } from '../../rascunho-guardado';
import { novoId } from '../../servidor';
import { Recusado } from '../../sem-sinal';
import { aoVoltarOSinal } from '../../sinal';

const API = 'rota.frete.pagamento.';
const COPIA = 'pagamentos'; // o que há a receber, para abrir a tela sem sinal; sem a conta
const PROPRIA = 'A própria pessoa ou Empresa';
const TIPOS: Record<string, string> = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg' };
const RETEM_DELE = 'A Empresa desconta INSS e SEST/SENAT e recolhe por você. O valor na conta pode ser menor. Peça o recibo.';
const RETEM_A_EMPRESA = 'Quem leva é autônomo sem CNPJ: a sua Empresa desconta INSS e SEST/SENAT deste pagamento, recolhe e dá o recibo. Confira as contas com o seu contador.';
const SO_EM_CONTA = 'Frete de autônomo, de cooperativa e de empresa com até 3 caminhões se paga só em conta. Dinheiro vivo e carta-frete são proibidos (Lei 11.442/2007, art. 5º-A).';

type Conta = { parentesco?: string; titular?: string; pix?: string | null; banco?: string | null; agencia?: string | null; conta?: string | null; mudou_em?: string | null };
type Parcela = {
  parcela: string; situacao: 'A pagar' | 'Recebido' | 'Não recebido'; valor: number; vence_em?: string | null; da_nota?: boolean | null;
  informado_por?: string | null; marcado_em?: string | null; pode_recebi: boolean; pode_nao_recebi: boolean; na_nota?: boolean; espera_sem_culpa: boolean; divida: boolean;
  contestacao?: string | null; responder_ate?: string | null; decidir_ate?: string | null; resposta?: string | null; comprovante?: string | null;
  guardado?: boolean; // marcado neste aparelho, sem sinal
};
type Frete = { frete: string; piso_da_volta?: number; retem_inss?: boolean; lado: 'Contratante' | 'Contratado'; outro_lado: string; rota: string; situacao: string; forma_de_pagamento?: string; prazo_dias_uteis: number; parcelas: Parcela[]; estadia_na_nota?: boolean; conta?: Conta | null; acerto?: Acerto | null; avarias?: { tipo: string; valor: number; acordado_em: string }[] };
// O Frete cancelado (#108): o app mostra quem deve o quê, e o dinheiro se acerta fora dele.
type Acerto = { trecho: number | null; volta?: number; estadias: EstadiaDevida[]; devido: number | null; recebido: number; diferenca: number | null; quem_paga: 'Contratante' | 'Contratado' | null };
type Dados = { a_pagar: Frete[]; a_receber: Frete[]; conta?: Conta | null; sugestao?: Conta | null; pode_mudar_conta: boolean; parentescos: string[]; impedimento?: string | null; antigos?: number };

type Marcado = Extract<RegistroGuardado, { metodo: 'rota.frete.pagamento.marcar' }>;
const meusGuardados = async () => (await pendentes().catch(() => [])).flatMap((r) => {
  const guardado = doRegistro(r);
  return guardado?.metodo === 'rota.frete.pagamento.marcar' ? [{ ...(guardado as Marcado), id: r.id }] : [];
});

/** A lista do servidor; sem sinal, a cópia do que há a receber. Por cima, o que foi marcado e ainda não subiu. */
async function abrir(todos: 0 | 1): Promise<{ lidos: Dados; daCopia: boolean }> {
  let tela: Dados;
  let daCopia = false;
  try {
    tela = await chamar(`${API}meus`, todos ? { todos } : undefined);
    if (tela.a_receber.length) await guardar(COPIA, { copia: true, a_receber: tela.a_receber }).catch(() => {});
    else await remover(COPIA).catch(() => {});
  } catch (erro) {
    const copia = semSinal(erro) && (await listar().catch(() => [])).find((r) => r.id === COPIA);
    if (!copia) throw erro;
    daCopia = true;
    tela = { a_pagar: [], a_receber: copia.corpo.a_receber as Frete[], pode_mudar_conta: false, parentescos: [] };
  }
  const guardados = await meusGuardados();
  const com = (f: Frete, p: Parcela): Parcela => {
    const ultimo = guardados.findLast(({ corpo }) => corpo.frete === f.frete && corpo.parcela === p.parcela)?.corpo;
    return ultimo ? { ...p, situacao: ultimo.recebi ? 'Recebido' : 'Não recebido', guardado: true, contestacao: null, pode_nao_recebi: false } : p;
  };
  return { lidos: { ...tela, a_receber: tela.a_receber.map((f) => ({ ...f, parcelas: f.parcelas.map((p) => com(f, p)) })) }, daCopia };
}

export default function Pagamentos() {
  const [tela, setTela] = useState<Dados>();
  const [recusado, setRecusado] = useState<{ id: string; motivo: string }>();
  const { erro, ocupado, agir } = useAcao();
  const [jaRecebidos, setJaRecebidos] = useState<string[]>([]); // os que se recolhem: já estavam recebidos quando a tela abriu
  const aberta = useRef({ falta: true, marcados: new Set<string>() }); // falta: esta abertura ainda não leu do servidor; marcados: nela, os que não somem da vista
  const leitura = useRef(0);
  const todos = useRef<0 | 1>(0); // 1 depois de pedir os antigos
  const [perguntada, setPergunta] = useState<Pergunta>(); // uma confirmação aberta por vez
  const [conta, setConta] = useState<Conta>(); // o que a pessoa digita da conta dela
  const ler = useCallback(async () => {
    const minha = ++leitura.current;
    const { erro: motivo, recusado: id } = await subir(); // o que ficou guardado vai antes: a tela já volta com ele
    const daMarca = (await meusGuardados()).some((g) => g.id === id);
    if (minha === leitura.current) setRecusado(daMarca ? { id: id!, motivo: motivo! } : undefined);
    const { lidos, daCopia } = await abrir(todos.current);
    if (minha !== leitura.current) return; // uma leitura velha não passa por cima da nova
    if (aberta.current.falta) {
      setJaRecebidos([...lidos.a_receber, ...lidos.a_pagar].filter((f) => quitado(f) && !aberta.current.marcados.has(f.frete)).map((f) => f.frete));
      aberta.current.falta = daCopia;
    }
    setTela(lidos);
  }, []);
  useFocusEffect(useCallback(() => {
    aberta.current = { falta: true, marcados: new Set() };
    void agir(ler);
    return aoVoltarOSinal(() => void agir(ler));
  }, [agir, ler]));

  const marcar = (f: Frete, p: Parcela, recebi: 0 | 1, no_prazo: 0 | 1 = 0) => agir(async () => {
    const guardado: Marcado = { metodo: 'rota.frete.pagamento.marcar', registro: marca(), corpo: { frete: f.frete, parcela: p.parcela, recebi, no_prazo, valor: p.valor } };
    await guardar(novoId(), guardado); // no aparelho antes de qualquer envio
    aberta.current.marcados.add(f.frete);
    await ler();
  });
  const comprovar = (f: Frete, p: Parcela) => agir(async () => {
    const arquivo = await escolherArquivo(Object.values(TIPOS).join(','));
    if (!arquivo) return;
    await chamar(`${API}comprovar`, { frete: f.frete, parcela: p.parcela, arquivo: arquivo.base64 });
    await ler();
  });
  const ver = (f: Frete, p: Parcela) => agir(() =>
    compartilhar(`/api/method/${API}comprovante?${new URLSearchParams({ frete: f.frete, parcela: p.parcela })}`, p.comprovante!, TIPOS[p.comprovante!.split('.').pop()!], false, false),
  );
  const recebe = !!tela && (!!tela.a_receber.length || !!tela.conta || !!tela.sugestao);
  const emDia = (fretes: Frete[]) => [...fretes].sort((x, y) => (proximo(x) ?? 'z').localeCompare(proximo(y) ?? 'z')); // o que vence antes, primeiro
  const recolhido = (f: Frete) => quitado(f) && jaRecebidos.includes(f.frete);
  const abertos = (fretes: Frete[]) => emDia(fretes.filter((f) => !recolhido(f)));
  // A leitura nova pode trazer a parcela já marcada em outro aparelho: a pergunta dela não vale mais.
  const pergunta = perguntada && tela?.a_receber.some((f) => f.parcelas.some((p) => chaveDa(f, p) === perguntada.chave && !p.guardado && (perguntada.qual === 'Recebi' ? p.pode_recebi : p.pode_nao_recebi))) ? perguntada : undefined;
  // Um botão cheio só: o da confirmação aberta, o da conta aberta ou o da primeira parcela que pede ação.
  const vez = !tela ? undefined : [...abertos(tela.a_receber), ...abertos(tela.a_pagar)].flatMap((f) => f.parcelas.filter((p) => pedeAcao(f, p)).map((p) => chaveDa(f, p)))[0];
  const principal = pergunta?.chave ?? (conta ? undefined : vez);
  const umFrete = (f: Frete) => (
    <View key={f.frete} role="article" aria-label={`Frete ${f.frete}`}>
      <Placa titulo={f.rota} nivel={3}>
        <Texto apoio>{`${f.lado === 'Contratado' ? 'De' : 'Com'} ${f.outro_lado}`}</Texto>
        {!!f.piso_da_volta && <Texto apoio>{`O valor do Frete já inclui ${real(f.piso_da_volta)} da volta vazia.`}</Texto>}
        {!!f.retem_inss && <Texto apoio>{f.lado === 'Contratado' ? RETEM_DELE : RETEM_A_EMPRESA}</Texto>}
        {!!f.parcelas.length && (
          <Lista>
            {f.parcelas.map((p) => (
              <UmaParcela key={p.parcela} f={f} p={p} ocupado={ocupado} principal={principal === chaveDa(f, p)} pergunta={pergunta} perguntar={setPergunta} marcar={(...x) => marcar(f, p, ...x)} comprovar={() => comprovar(f, p)} ver={() => ver(f, p)} />
            ))}
          </Lista>
        )}
        {!!f.acerto && <OAcerto a={f.acerto} />}
        {!!f.avarias?.length && <Avarias f={f} />}
        {f.lado === 'Contratante' && f.parcelas.some((p) => p.situacao !== 'Recebido') && <OndePagar f={f} />}
      </Placa>
    </View>
  );
  const lista = (titulo: string, fretes: Frete[]) => {
    if (!fretes.length) return null;
    const soma = somaAberta(fretes);
    const frase = fraseDoTotal(soma, fretes);
    const total = soma || !fretes.some((f) => f.acerto) ? real(soma) : ''; // com acerto em aberto, "R$ 0,00" diria que não falta nada
    return (
      <>
        <Placa viva titulo={titulo} fala={`${total ? `${titulo}: ${total}` : titulo}. ${frase}`}>
          {!!total && <Valor viva>{total}</Valor>}
          <Texto viva>{frase}</Texto>
        </Placa>
        {abertos(fretes).map(umFrete)}
      </>
    );
  };
  const quitados = [...(tela?.a_receber ?? []), ...(tela?.a_pagar ?? [])].filter(recolhido);
  return (
    <Tela>
      <Titulo>Pagamentos do Frete</Titulo>
      <Texto apoio>O pagamento é feito fora do app, direto entre a Empresa e quem leva a carga. Aqui cada lado acompanha o que falta.</Texto>
      <Aviso texto={erro} />
      {!!recusado && <Recusado key={recusado.id} texto={`Uma marca guardada foi recusada: ${recusado.motivo}`} botao="Apagar a marca recusada" ocupado={ocupado} apagar={() => agir(() => remover(recusado.id).then(ler))} />}
      {!tela && !erro && <Carregando oque="Buscando os seus pagamentos"><OssoPlaca><OssoDados n={3} /><Bloco /></OssoPlaca><OssoPlaca><OssoDados n={3} /></OssoPlaca></Carregando>}
      {!tela && !!erro && erro !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      <Aviso texto={tela?.impedimento ?? ''} />
      {!!tela && (
        <Duas>
          <Coluna>
            {!tela.a_pagar.length && !tela.a_receber.length && !tela.antigos && <Vazio titulo="Você ainda não tem Frete fechado" texto="Quando fechar um, o valor aparece aqui, com o prazo. O dinheiro não passa pelo app." />}
            {lista('A receber', tela.a_receber)}
            {lista('A pagar', tela.a_pagar)}
            {!!quitados.length && <Recolhido nivel={2} titulo={`Já recebidos (${quitados.length})`}>{quitados.map(umFrete)}</Recolhido>}
            {!!tela.antigos && <Botao e={botoes} secundario texto={`Ver os mais antigos (${tela.antigos})`} ocupado={ocupado} acao={() => { todos.current = 1; void agir(ler); }} />}
          </Coluna>
          <Coluna estreita>
            {recebe && (tela.conta || tela.pode_mudar_conta) && (
              <MinhaConta tela={tela} form={conta} setForm={setConta} principal={!pergunta} ocupado={ocupado} salvar={(corpo) => agir(async () => { await chamar(`${API}salvar_conta`, corpo); setConta(undefined); await ler(); })} />
            )}
          </Coluna>
        </Duas>
      )}
    </Tela>
  );
}

/** A parcela sem valor, que ninguém pode marcar: o adiantamento já cobriu tudo ou a conta do trecho ainda não saiu. */
const semValor = (p: Parcela) => p.situacao === 'A pagar' && !p.valor && !p.pode_recebi && !p.pode_nao_recebi;
const recebida = (p: Parcela) => p.situacao === 'Recebido' && !p.guardado;
const quitado = (f: Frete) => f.situacao !== 'Cancelado' && !f.acerto && !f.avarias?.length && f.parcelas.some(recebida) && f.parcelas.every((p) => recebida(p) || semValor(p));
const proximo = (f: Frete) => f.parcelas.flatMap((p) => (p.situacao !== 'Recebido' && !semValor(p) && p.vence_em ? [p.vence_em] : [])).sort()[0];
/** O Frete cancelado fica fora: ele se acerta por fora, e a conta aparece no cartão dele. */
const somaAberta = (fretes: Frete[]) => fretes.filter((f) => f.situacao !== 'Cancelado').flatMap((f) => f.parcelas).reduce((n, p) => (p.situacao === 'Recebido' ? n : n + p.valor), 0);

/** O que o total diz. "Tudo recebido" só com toda parcela marcada e sem nada a acertar por fora. */
function fraseDoTotal(soma: number, fretes: Frete[]) {
  const noCaminho = fretes.filter((f) => f.acerto && f.situacao !== 'Cancelado');
  if (soma) return `O que ainda não foi marcado como recebido.${noCaminho.some((f) => f.acerto!.devido === null) ? ' Falta somar o trecho do Frete que terminou no caminho.' : ''}`;
  if (noCaminho.length) return 'Falta acertar o Frete que terminou no caminho. A conta está nele.';
  if (fretes.some((f) => f.situacao === 'Cancelado')) return 'Nada em aberto aqui. O Frete cancelado se acerta entre vocês.';
  return fretes.every((f) => f.parcelas.every((p) => p.situacao === 'Recebido')) ? 'Tudo já foi marcado como recebido.' : 'Nada em aberto.';
}

/** No próprio dia, "Vence hoje"; "Venceu hoje" quando a hora passou: é o servidor que diz, ao deixar marcar Não recebi. */
/** O dia de Brasília, que é o dos prazos: sem horário de verão desde 2019, são 3 horas a menos que o UTC. */
const hojeAqui = () => new Date(Date.now() - 3 * 3600e3).toISOString().slice(0, 10);
function vencimento(p: Parcela, prazo: number): { texto: string; tom?: 'erro' | 'aviso' } {
  if (!p.vence_em) return { texto: p.parcela === 'Adiantamento' ? 'Vence quando o caminhão sai carregado.' : prazo ? `Vence ${prazo} dias úteis depois da entrega.` : 'Vence na entrega.' };
  const [vence, hoje] = [p.vence_em.slice(0, 10), hojeAqui()];
  if (vence > hoje) return { texto: `Vence em ${dia(p.vence_em)}.` };
  if (vence < hoje) return { texto: `Venceu em ${dia(p.vence_em)}.`, tom: 'erro' };
  return p.pode_nao_recebi || p.situacao === 'Não recebido' ? { texto: 'Venceu hoje.', tom: 'erro' } : { texto: 'Vence hoje.', tom: 'aviso' };
}

function situacao(p: Parcela, dele: boolean) {
  if (p.guardado) return `${p.situacao}, guardado neste aparelho. Vai sozinho quando o sinal voltar.`;
  if (p.situacao === 'A pagar') return dele ? 'A receber.' : 'A pagar.';
  const quem = p.informado_por === 'Plataforma' ? 'decidido pela plataforma' : dele ? 'informado por você' : 'informado por quem recebe';
  return `${p.situacao}, ${quem}${p.marcado_em ? ` em ${dia(p.marcado_em)}` : ''}.`;
}

const contestacao = (p: Parcela, dele: boolean) =>
  p.contestacao === 'Com a Empresa' ? `${dele ? 'A Empresa tem' : 'Você tem'} até ${quando(p.responder_ate!)} para pagar ou enviar o comprovante. Sem solução, a plataforma decide.`
  : p.contestacao === 'Aberta' ? `A plataforma decide até ${dia(p.decidir_ate!)}.`
  : p.divida ? `A plataforma confirmou a dívida. ${dele ? 'A Empresa' : 'A sua Empresa'} não publica nem contrata Frete até pagar.`
  : '';

// A situação da parcela usa os tons do Frete: neutra, certa e parada. Quem chama a atenção na aberta é o vencimento.
const DA_PARCELA = { 'A pagar': 'Pendente', Recebido: 'Concluído', 'Não recebido': 'Interrompida' };

type Pergunta = { chave: string; qual: 'Recebi' | 'Não recebi' };
const chaveDa = (f: Frete, p: Parcela) => `${f.frete}/${p.parcela}`;
/** A vez é desta pessoa: marcar o que já venceu ou, na Empresa, mandar o comprovante. */
const pedeAcao = (f: Frete, p: Parcela) =>
  f.lado === 'Contratado' ? f.situacao !== 'Cancelado' && p.situacao === 'A pagar' && p.pode_recebi && !!p.vence_em && p.vence_em.slice(0, 10) <= hojeAqui()
  : p.contestacao === 'Com a Empresa' || p.divida;

type Acoes = {
  f: Frete; p: Parcela; ocupado: boolean; principal: boolean; pergunta?: Pergunta; perguntar: (x?: Pergunta) => void;
  marcar: (recebi: 0 | 1, no_prazo?: 0 | 1) => Promise<void>; comprovar: () => void; ver: () => void;
};

function UmaParcela({ f, p, ocupado, principal, pergunta, perguntar, marcar, comprovar, ver }: Acoes) {
  const chave = chaveDa(f, p);
  const confirmando = pergunta?.chave === chave ? pergunta.qual : undefined;
  const responder = async (...x: [0 | 1, (0 | 1)?]) => { await marcar(...x); perguntar(); };
  // O botão tocado some com a confirmação: o foco do teclado e do leitor de tela, na web, vai para a situação.
  const aSituacao = useRef<ComponentRef<typeof View>>(null);
  const perguntava = useRef(false);
  useEffect(() => {
    if (perguntava.current && !pergunta) aSituacao.current?.focus();
    perguntava.current = !!confirmando;
  }, [pergunta, confirmando]);
  const dele = f.lado === 'Contratado';
  const daEstadia = p.parcela.startsWith('Estadia');
  const naNota = p.na_nota; // senão, ela tem documento só dela (#106)
  const qual = daEstadia ? `a ${p.parcela}` : `o ${p.parcela.toLowerCase()}`; // "Recebi o adiantamento", "comprovante do adiantamento"
  const comRota = (texto: string) => ({ texto, nome: `${texto}, ${f.rota}` }); // o mesmo botão aparece em outros Fretes
  const aberta = contestacao(p, dele);
  const cancelado = f.situacao === 'Cancelado' && p.situacao === 'A pagar';
  const vence = vencimento(p, f.prazo_dias_uteis);
  const vazia = semValor(p);
  const semConta = vazia && !!f.acerto && f.acerto.devido === null;
  return (
    <View role="group" aria-label={p.parcela} style={{ gap: 10 }}>
      <View style={e.entre}>
        <Text style={[e.forte, e.divideLinha]}>{p.parcela}</Text>
        {!semConta && <Text style={[e.forte, e.numero]}>{real(p.valor)}</Text>}
      </View>
      <View ref={aSituacao} tabIndex={-1}>
        <Situacao viva situacao={DA_PARCELA[p.situacao]} texto={cancelado ? 'O Frete foi cancelado. Se este dinheiro já tinha caído, marque aqui.' : semConta ? 'Falta a conta do trecho.' : vazia ? 'Nada em aberto nesta parcela.' : situacao(p, dele)} />
      </View>
      {p.situacao !== 'Recebido' && !cancelado && !vazia && (vence.tom ? <Selo texto={vence.texto} tom={vence.tom} /> : <Texto apoio>{vence.texto}</Texto>)}
      {p.da_nota === false && !semConta && <Texto apoio>Este é o valor combinado. O valor final é o da Nota, quando ela for autorizada.</Texto>}
      {p.da_nota === true && <Texto apoio>{`Total da Nota, menos o adiantamento${f.estadia_na_nota ? ' e a Estadia da coleta' : ''}.`}</Texto>}
      {daEstadia && <Texto apoio>{`${naNota ? 'Já está no total da Nota' : 'Tem documento só dela, fora do total da Nota'}. A conta está na tela da Viagem.`}</Texto>}
      {p.espera_sem_culpa && (
        <Texto apoio>{dele ? 'Se você parar para esperar o adiantamento, a espera não conta como atraso seu.' : 'Se o caminhão parar para esperar o adiantamento, a espera não conta como atraso de quem leva.'}</Texto>
      )}
      {!!aberta && <Texto apoio>{aberta}</Texto>}
      {!!p.resposta && <Texto apoio>{`Decisão da plataforma: ${p.resposta}`}</Texto>}
      {!!p.comprovante && <Botao secundario e={botoes} {...comRota(`Ver o comprovante d${qual}`)} ocupado={ocupado} acao={ver} />}
      {!dele && (p.contestacao === 'Com a Empresa' || p.contestacao === 'Aberta' || p.divida) && (
        <Botao e={botoes} secundario={!principal} {...comRota(`Enviar o comprovante d${qual}`)} ocupado={ocupado} acao={comprovar} />
      )}
      {dele && !p.guardado && !confirmando && (
        <>
          {p.pode_recebi && <Botao e={botoes} secundario={!principal} {...comRota(`Recebi ${qual}`)} ocupado={ocupado} acao={() => perguntar({ chave, qual: 'Recebi' })} />}
          {p.pode_nao_recebi && <Botao secundario e={botoes} {...comRota(`Não recebi ${qual}`)} ocupado={ocupado} acao={() => perguntar({ chave, qual: 'Não recebi' })} />}
        </>
      )}
      {!!confirmando && (
        <>
          <Text role="alert" style={e.texto}>
            {confirmando === 'Recebi' ? `Confirme na sua conta: caíram ${real(p.valor)}? Depois de marcar, só a plataforma desfaz.` : 'A Empresa será avisada e terá 2 dias úteis para pagar ou enviar o comprovante.'}
          </Text>
          {confirmando === 'Não recebi' ? <Botao e={botoes} texto="Confirmar que não recebi" ocupado={ocupado} acao={() => responder(0)} />
            : p.situacao === 'Não recebido' ? (
              <>
                <Botao e={botoes} texto="Recebi agora, com atraso" ocupado={ocupado} acao={() => responder(1)} />
                <Botao e={botoes} secundario texto="Já tinha caído no prazo, eu me enganei" ocupado={ocupado} acao={() => responder(1, 1)} />
              </>
            ) : <Botao e={botoes} texto="Confirmar que recebi" ocupado={ocupado} acao={() => responder(1)} />}
          <Botao secundario e={botoes} texto="Voltar" ocupado={ocupado} acao={() => perguntar()} />
        </>
      )}
    </View>
  );
}

function OAcerto({ a }: { a: Acerto }) {
  return (
    <View role="group" aria-label="Acerto do Frete" style={{ gap: 8 }}>
      <Resumo e={e} rotulo="Valor devido pelo trecho feito" valor={a.trecho === null ? 'Ainda sem a conta do trecho' : real(a.trecho)} />
      {!!a.volta && <Resumo e={e} rotulo="Volta ou novo destino, que a Empresa também paga" valor={real(a.volta)} />}
      <EstadiasDevidas estadias={a.estadias} />
      <Resumo e={e} rotulo="Já recebido" valor={real(a.recebido)} />
      <Text role="status" style={e.forte}>
        {a.devido === null ? 'Falta saber até onde o caminhão foi. Se o app não souber, combinem o valor entre vocês.'
          : a.quem_paga === 'Contratante' ? `A Empresa deve ${real(a.diferenca!)} a quem levou.`
          : a.quem_paga === 'Contratado' ? `O que já foi recebido passou do valor devido. Valor a acertar: ${real(a.diferenca!)}.` : 'Nada a acertar.'}
      </Text>
      <Texto apoio>O app não cobra nem devolve dinheiro, e não há multa. O acerto é entre vocês.</Texto>
    </View>
  );
}

/** Avaria e falta (#109): só o que os dois lados acordaram, à parte. O frete é devido inteiro. */
const Avarias = ({ f }: { f: Frete }) => (
  <View role="group" aria-label="Avaria ou falta a acertar" style={{ gap: 8 }}>
    {f.avarias!.map((a) => (
      <Resumo key={`${a.tipo}-${a.acordado_em}`} e={e} rotulo={`${a.tipo}, acordo de ${quando(a.acordado_em)}`} valor={`${real(a.valor)}, de quem levou para a Empresa`} />
    ))}
    <Texto apoio>Este valor se acerta por fora, sem descontar do frete.</Texto>
  </View>
);

function DadosDaConta({ conta }: { conta: Conta }) {
  return (
    <>
      <Resumo e={e} rotulo="Titular" valor={`${conta.titular}${conta.parentesco === PROPRIA ? '' : ` (${conta.parentesco!.toLowerCase()} de quem recebe)`}`} />
      {!!conta.pix && <Resumo e={e} rotulo="Chave Pix" valor={conta.pix} />}
      {!!conta.conta && <Resumo e={e} rotulo="Banco, agência e conta" valor={`${conta.banco}, ${conta.agencia}, ${conta.conta}`} />}
    </>
  );
}

function OndePagar({ f }: { f: Frete }) {
  return (
    <View role="group" aria-label="Onde pagar" style={{ gap: 8 }}>
      <Text style={e.forte}>{`Onde pagar${f.forma_de_pagamento ? `, por ${f.forma_de_pagamento}` : ''}`}</Text>
      {f.conta ? <DadosDaConta conta={f.conta} /> : <Texto apoio>Quem recebe ainda não informou a conta aqui. Peça para ele preencher na tela Pagamentos.</Texto>}
      {!!f.conta?.mudou_em && (
        <Aviso texto={`Atenção: esta conta mudou em ${quando(f.conta.mudou_em)}, depois de fechado o Frete. Antes de pagar, confirme por telefone com quem recebe.`} />
      )}
      <Texto apoio>{`O titular é o que quem recebe declarou. ${SO_EM_CONTA}`}</Texto>
    </View>
  );
}

type DaConta = { tela: Dados; form?: Conta; setForm: (x?: Conta) => void; principal: boolean; ocupado: boolean; salvar: (corpo: Conta) => Promise<void> };
function MinhaConta({ tela, form, setForm, principal, ocupado, salvar }: DaConta) {
  const campo = (rotulo: string, nome: keyof Conta, dica?: string) => (
    <Campo e={botoes} rotulo={rotulo} valor={form?.[nome]} mudar={(v) => setForm({ ...form, [nome]: v })} placeholder={dica} maxLength={140} />
  );
  return (
    <Placa titulo="Sua conta para receber">
      <Texto apoio>{`A Empresa que contratou vê esta conta e não muda. ${SO_EM_CONTA}`}</Texto>
      {!form && (
        <>
          {tela.conta ? <DadosDaConta conta={tela.conta} /> : <Texto apoio>Você ainda não informou onde recebe.</Texto>}
          {tela.pode_mudar_conta && (
            <Botao secundario e={botoes} texto={tela.conta ? 'Mudar a conta' : 'Informar a conta'} ocupado={ocupado}
              acao={() => setForm({ parentesco: PROPRIA, ...(tela.conta ?? tela.sugestao), mudou_em: undefined })} />
          )}
        </>
      )}
      {!!form && (
        <>
          <Escolha e={daEscolha} rotulo="De quem é a conta" opcoes={Object.fromEntries(tela.parentescos.map((p) => [p, p]))} valor={form.parentesco} mudar={(parentesco) => setForm({ ...form, parentesco, titular: undefined })} />
          {form.parentesco !== PROPRIA && campo('Nome do titular', 'titular')}
          {campo('Chave Pix', 'pix')}
          <Texto apoio>Se preferir transferência, informe também o banco, a agência e a conta.</Texto>
          {campo('Número do banco', 'banco', '001')}
          {campo('Agência', 'agencia')}
          {campo('Conta, com o dígito', 'conta')}
          {!!tela.conta && <Texto apoio>Com Frete a receber, a Empresa é avisada de que a conta mudou.</Texto>}
          <Botao e={botoes} secundario={!principal} texto="Salvar a conta" ocupado={ocupado} acao={() => salvar(form)} />
          <Botao secundario e={botoes} texto="Voltar" nome="Voltar sem salvar a conta" ocupado={ocupado} acao={() => setForm(undefined)} />
        </>
      )}
    </Placa>
  );
}
