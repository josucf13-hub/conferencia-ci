import { useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Linking, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoDados, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { dia, FECHADO, real } from '../../frete';
import { Aviso, botoes, Coluna, Dados, daEscolha, Duas, e, LinkTexto, Lista, Placa, Recolhido, Situacao, Tela, Texto, Titulo, Valor, Voltar } from '../../pecas';
import { useAoVoltar } from '../../reler';

// Formato de rota.frete.patrocinio.painel (rota/frete/test_patrocinio.py). Quem paga vê só nome e até quando.
const API = 'rota.frete.patrocinio.';
type Pessoa = { name: string; nome: string; situacao: 'Convidada' | 'Recusada' | 'Ativa' | 'Encerrada'; pago: boolean; inicio: string | null; fim: string | null };
type Ciclo = 'Mensal' | 'Anual';
type Cobranca = { vencimento: string; valor: number; situacao: string; link: string | null; devolucao_link: string | null };
type Painel = {
  entidade: string | null;
  ligada: boolean;
  preco: number;
  preco_anual: number;
  membros: { name: string; nome: string }[] | null; // só na Entidade
  pessoas: Pessoa[];
  ciclo: Ciclo | null;
  assinada: boolean; // já paga por alguém: o ciclo não muda mais
  valor: number | null;
  renovacao: string | null;
  venceu_em: string | null;
  cobrancas: Cobranca[];
};

const estado = (p: Pessoa) =>
  p.situacao === 'Convidada'
    ? 'Convite sem resposta'
    : p.situacao === 'Recusada'
      ? 'Recusou o convite'
      : !p.pago
        ? `Aceitou. A cobertura a partir de ${dia(p.inicio!)} espera o seu pagamento`
        : p.situacao === 'Ativa'
          ? `Pago até ${dia(p.fim!)}`
          : `Saiu. Coberto até ${dia(p.fim!)}`;
// As cores e os ícones são os do Frete: em dia, esperando, recusado e parado.
const corDa = (p: Pessoa) => (p.situacao === 'Recusada' ? 'Recusada' : p.situacao === 'Encerrada' ? 'Encerrada' : p.situacao === 'Ativa' && p.pago ? 'Concluído' : 'Convidado');
const DA_COBRANCA: Record<string, string> = { Pendente: 'Convidado', Vencida: 'Interrompida', Paga: 'Concluído', 'Devolução pedida': 'Convidado', Devolvida: 'Encerrada', Removida: 'Cancelada' };

const pedeAcao = (c: Cobranca) => !!c.link || (!!c.devolucao_link && c.situacao === 'Devolução pedida');

export default function Patrocinio() {
  const { entidade } = useLocalSearchParams<{ entidade?: string }>();
  const [painel, setPainel] = useState<Painel>();
  const [alvo, setAlvo] = useState('');
  const [ciclo, setCiclo] = useState<Ciclo>('Mensal');
  const [aviso, setAviso] = useState('');
  const [parando, setParando] = useState(''); // o primeiro toque em "Parar de pagar" pergunta
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que começou antes de um convite não passa por cima dele

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lido = await chamar(`${API}painel${entidade ? `?entidade=${encodeURIComponent(entidade)}` : ''}`);
      if (minha === vez.current) setPainel(lido);
    } catch (motivo) {
      if (minha === vez.current) throw motivo;
    }
  }, [entidade]);
  useAoVoltar(useCallback(() => calado(ler), [calado, ler]));
  const fazer: Fazer = (acao, dados, ok) =>
    agir(async () => {
      setAviso('');
      const novo = await chamar(API + acao, { ...(entidade ? { entidade } : {}), ...dados });
      vez.current++;
      setPainel(novo);
      setAlvo('');
      setParando('');
      setAviso(ok);
    });
  const pedem = (painel?.cobrancas ?? []).filter(pedeAcao).reverse(); // o servidor manda da mais nova para a mais velha: aqui, a que vence antes primeiro
  const outras = (painel?.cobrancas ?? []).filter((c) => !pedeAcao(c));

  if (erro === FECHADO)
    return (
      <Tela>
        <Titulo>Patrocínio do plano</Titulo>
        <Aviso texto={erro} />
      </Tela>
    );
  return (
    <Tela>
      {!!entidade && <Voltar href="/entidade" texto="Voltar à Entidade" />}
      <Titulo>Patrocínio do plano</Titulo>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={erro ? '' : aviso} />
      {!painel && !erro && <Carregando oque="Buscando o seu patrocínio"><OssoPlaca><OssoDados n={3} /></OssoPlaca><OssoPlaca><OssoLinhas n={3} /></OssoPlaca></Carregando>}
      {!painel && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!painel && !painel.ligada && <Aviso tom="info" texto="A assinatura ainda não está aberta. Enquanto isso, a emissão segue liberada." />}
      {!!painel?.ligada && (
        <>
          <Aviso texto={painel.venceu_em ? `A sua cobrança venceu em ${dia(painel.venceu_em)}. Depois de 7 dias de atraso, a cobertura para.` : ''} />
          <Duas>
            <Coluna>
              {(painel.assinada || !!pedem.length) && (
                <Placa titulo="O que você paga">
                  {painel.assinada && (
                    <>
                      <View>
                        <Valor>{real(painel.valor!)}</Valor>
                        <Texto apoio>{painel.ciclo === 'Anual' ? 'Por ano, com todos' : 'Por mês, com todos'}</Texto>
                      </View>
                      <Dados
                        linhas={[
                          ['Caminhoneiros que aceitaram', String(painel.pessoas.filter((p) => p.situacao === 'Ativa').length)],
                          ...(painel.renovacao && !painel.venceu_em ? [['Próxima renovação', dia(painel.renovacao)] as [string, string]] : []),
                        ]}
                      />
                    </>
                  )}
                  {!!pedem.length && <Lista>{pedem.map((c, i) => <UmaCobranca key={i} c={c} principal={i === 0} />)}</Lista>}
                </Placa>
              )}
              <Convidar painel={painel} alvo={alvo} setAlvo={setAlvo} ciclo={ciclo} setCiclo={setCiclo} principal={!pedem.length} ocupado={ocupado} fazer={fazer} />
            </Coluna>
            <Coluna estreita>
              <Placa titulo="Caminhoneiros">
                <Texto apoio>Você vê só o nome e até quando cada um está coberto.</Texto>
                {!painel.pessoas.length && <Texto>Ninguém ainda. A cobertura começa quando a pessoa aceita e você paga.</Texto>}
                {!!painel.pessoas.length && (
                  <Lista>
                    {painel.pessoas.map((p) => (
                      <View key={p.name} role="region" aria-label={p.nome} style={{ gap: 10 }}>
                        <Text style={e.forte}>{p.nome}</Text>
                        <Situacao situacao={corDa(p)} texto={estado(p)} />
                        {parando === p.name && <Parar p={p} painel={painel} ocupado={ocupado} voltar={() => setParando('')} parar={() => fazer('parar', { patrocinado: p.name }, 'Pronto. A pessoa foi avisada de até quando está coberta.')} />}
                        {['Ativa', 'Convidada'].includes(p.situacao) && parando !== p.name && (
                          <Botao
                            secundario
                            e={botoes}
                            ocupado={ocupado}
                            texto={p.situacao === 'Ativa' ? `Parar de pagar o plano de ${p.nome}` : `Tirar ${p.nome} da lista`}
                            acao={() => (p.situacao === 'Ativa' ? setParando(p.name) : fazer('parar', { patrocinado: p.name }, 'Pronto.'))}
                          />
                        )}
                      </View>
                    ))}
                  </Lista>
                )}
              </Placa>
              {!!outras.length && (
                <Placa>
                  <Recolhido nivel={2} titulo={`Outras cobranças (${outras.length})`} aberto={outras.some((c) => ['Pendente', 'Vencida'].includes(c.situacao))}>
                    <Lista>{outras.map((c, i) => <UmaCobranca key={i} c={c} />)}</Lista>
                  </Recolhido>
                </Placa>
              )}
            </Coluna>
          </Duas>
        </>
      )}
    </Tela>
  );
}

/** A pergunta antes de parar: até quando a pessoa fica coberta e, na última, o que acontece com a assinatura (rota/nucleo/plano/patrocinio.py). */
function Parar({ p, painel, ocupado, voltar, parar }: { p: Pessoa; painel: Painel; ocupado: boolean; voltar: () => void; parar: () => void }) {
  const depois = !p.pago ? ', e a cobertura que esperava o seu pagamento não começa.'
    : painel.venceu_em ? ', e a cobertura não continua, porque a cobrança venceu.' : ` e continua coberta até ${dia(p.fim!)}, porque já está pago.`;
  const ultima = p.pago && painel.pessoas.filter((x) => x.situacao === 'Ativa').length === 1;
  return (
    <>
      <Text role="alert" style={e.forte}>{`Parar de pagar o plano de ${p.nome}? A pessoa recebe um aviso${depois}`}</Text>
      {ultima && <Texto>É a última pessoa que você paga: a sua assinatura acaba. Se for a sua primeira assinatura, com até 7 dias, o app pede a devolução do que você pagou, e a cobertura acaba hoje.</Texto>}
      <Botao e={botoes} secundario texto="Sim, parar de pagar" ocupado={ocupado} acao={parar} />
      <Botao e={botoes} secundario texto="Continuar pagando" ocupado={ocupado} acao={voltar} />
    </>
  );
}

type Fazer = (acao: string, dados: Record<string, unknown>, ok: string) => Promise<void>;

/** Quem, como pagar, e a conta: quanto custa, para quantos e até quando, sempre antes do botão. */
function Convidar({ painel, alvo, setAlvo, ciclo, setCiclo, principal, ocupado, fazer }: {
  painel: Painel; alvo: string; setAlvo: (v: string) => void; ciclo: Ciclo; setCiclo: (c: Ciclo) => void; principal: boolean; ocupado: boolean; fazer: Fazer;
}) {
  const anual = (painel.assinada ? painel.ciclo : ciclo) === 'Anual';
  const ate = !painel.assinada || !painel.renovacao ? `${anual ? '1 ano' : '1 mês'} por pagamento. Renova até você parar`
    : painel.venceu_em ? 'Só depois de pagar a cobrança vencida' : `Os dias até ${dia(painel.renovacao)} e, depois, cada renovação`;
  return (
    <Placa titulo="Convidar">
      <Texto>
        {`Você paga o plano de Caminhoneiros que emitem com CNPJ: ${real(painel.preco)} por caminhão no mês, ou ${real(painel.preco_anual)} no ano. A cobrança é uma só, com todos, no começo de cada período, e a cobertura só vale depois de paga. Quem entra no meio tem uma cobrança só dos dias até a renovação.`}
      </Texto>
      {painel.membros?.length === 0 ? (
        <>
          <Texto>Nenhum membro aprovado emite com CNPJ.</Texto>
          <LinkTexto href="/entidade" texto="Ver os membros da Entidade" />
        </>
      ) : (
        <>
          {painel.membros ? (
            <Escolha e={daEscolha} rotulo="Membro" opcoes={Object.fromEntries(painel.membros.map((m) => [m.name, m.nome]))} valor={alvo} mudar={setAlvo} />
          ) : (
            <Campo e={botoes} rotulo="CNPJ do Caminhoneiro" formato="cnpj" valor={alvo} mudar={setAlvo} />
          )}
          {!painel.assinada && <Escolha e={daEscolha} rotulo="Como pagar" opcoes={{ Mensal: 'Por mês', Anual: 'Por ano' }} valor={ciclo} mudar={(c) => setCiclo(c as Ciclo)} />}
          <Dados linhas={[['Preço de cada caminhão', `${real(anual ? painel.preco_anual : painel.preco)} por ${anual ? 'ano' : 'mês'}`], ['Para quantos', '1 Caminhoneiro, com os caminhões dele'], ['Até quando', ate]]} />
          <Botao
            e={botoes}
            secundario={!principal}
            texto="Convidar"
            ocupado={ocupado}
            acao={() => fazer('convidar', { ...(painel.membros ? { membro: alvo } : { cnpj: alvo }), ciclo }, 'Convite feito. Quem tem conta aceita ou recusa na tela Plano. Com o aceite, a cobrança aparece aqui.')}
          />
          <Texto apoio>O convite não cobra nada. A cobrança aparece aqui depois do aceite.</Texto>
        </>
      )}
    </Placa>
  );
}

function UmaCobranca({ c, principal }: { c: Cobranca; principal?: boolean }) {
  return (
    <View style={{ gap: 10 }}>
      <Situacao situacao={DA_COBRANCA[c.situacao] ?? 'Encerrada'} texto={`${dia(c.vencimento)}: ${real(c.valor)}, ${c.situacao.toLowerCase()}`} />
      {!!c.link && <Botao e={botoes} secundario={!principal} icone="receipt" texto={`Pagar ${real(c.valor)}`} nome={`Pagar ${real(c.valor)}, vencimento ${dia(c.vencimento)}`} acao={() => Linking.openURL(c.link!)} />}
      {!!c.devolucao_link && c.situacao === 'Devolução pedida' && (
        <>
          {/* Rascunho: texto sujeito à revisão jurídica, o mesmo da tela Plano (#90). */}
          <Texto apoio>Boleto: a devolução só começa depois que você informar os dados bancários na página do Asaas.</Texto>
          <Botao e={botoes} secundario={!principal} texto="Informar dados para a devolução" nome={`Informar dados para a devolução de ${real(c.valor)}, vencimento ${dia(c.vencimento)}`} acao={() => Linking.openURL(c.devolucao_link!)} />
        </>
      )}
    </View>
  );
}
