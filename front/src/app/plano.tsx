import { Fragment, useEffect, useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from '../api';
import { Bloco, Chegou, Osso, OssoDados, OssoPlaca, OssoSelo, OssoTitulo, TelaCarregando } from '../carregando';
import { Botao } from '../componentes';
import { Aviso, BotaoLink, botoes, Chamada, Coluna, Dados, data, Duas, e, Lembretes, Lista, Placa, real, Recolhido, Selo, Tela, Texto, Titulo, type Tom } from '../pecas';
import { alvo, cor, espaco, raio } from '../tema';
import { porque } from '../mensagem';
import { QuemSomos } from '../suporte';

// Formato de rota.nucleo.plano.meu_plano (rota/emissor/test_plano.py). O autônomo recebe só { mostrar: false }.
type Cobranca = { vencimento: string; valor: number; situacao: string; link: string | null; devolucao_link: string | null; forma?: string };
type Plano = {
  mostrar: boolean;
  ligada?: boolean;
  gestor?: boolean;
  situacao?: 'Em teste' | 'Assinada' | 'Cancelada';
  teste_ate?: string;
  teste_dias?: number;
  emite_ate?: string | null; // cancelado: o último dia em que ainda emite
  ciclo?: 'Mensal' | 'Anual' | null;
  valor?: number | null;
  mensal?: number;
  anual?: number;
  veiculos?: number;
  fixo?: boolean;
  bloqueio?: string | null;
  link?: string | null;
  devolucao_ate?: string | null;
  reassinatura?: boolean; // o CNPJ já teve plano: sem devolução automática, emite depois de pagar
  cobrancas?: Cobranca[];
  // Só para o caminhoneiro com CNPJ (#119). Sem `pago`, ainda não cobre. `fim`: último dia coberto, se acabou ou se quem paga está em
  // atraso (`venceu_em`); `assumir_ate`: os 7 dias a mais de quem já teve um mês inteiro pago.
  patrocinio?: {
    quem: string;
    ativa: boolean;
    pago: boolean;
    inicio: string;
    fim: string | null;
    assumir_ate: string | null;
    venceu_em: string | null;
  } | null;
  convites?: { name: string; quem: string }[];
};

// Dias até o fim do teste, contando hoje como o primeiro (teste_ate é a data, sem hora).
const diasAte = (iso: string) => {
  const hoje = new Date();
  const fim = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return Math.max(0, Math.round((fim.getTime() - new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate()).getTime()) / 86400000) + 1);
};

export default function TelaPlano() {
  const [plano, setPlano] = useState<Plano | null>(null);
  const [ciclo, setCiclo] = useState<'Mensal' | 'Anual'>('Mensal');
  const [erro, setErro] = useState('');
  const [aviso, setAviso] = useState('');
  const [cancelando, setCancelando] = useState(false);
  const [assinando, setAssinando] = useState(false);

  async function agir(acao: () => Promise<Plano>) {
    setErro('');
    setAviso('');
    try {
      const novo = await acao();
      setPlano(novo);
      return novo;
    } catch (x) {
      setErro(porque(x));
    }
  }

  useEffect(() => {
    agir(() => chamar('rota.nucleo.plano.meu_plano'));
  }, []);

  const pagar = (link: string) => Linking.openURL(link);
  const assinar = async () => {
    setAssinando(true); // dois toques não criam duas assinaturas
    const novo = await agir(() => chamar('rota.nucleo.plano.assinar', { ciclo }));
    setAssinando(false);
    if (novo?.link) pagar(novo.link);
  };

  // A forma se escolhe na página da cobrança; sem cobrança em aberto, na próxima.
  const mudarForma = async () => {
    const novo = await agir(() => chamar('rota.nucleo.plano.mudar_forma', {}));
    if (novo?.link) pagar(novo.link);
    else if (novo) setAviso('Você escolhe Pix, boleto ou cartão na próxima cobrança.');
  };

  if (!plano && !erro) {
    return (
      <TelaCarregando oque="Buscando o seu plano">
        <View style={e.chamada}>
          <OssoTitulo linhas={2} ouvir />
          <OssoSelo />
        </View>
        <Duas>
          <Coluna><Placa><OssoDados n={2} /><Osso /><Bloco /><Bloco /></Placa></Coluna>
          <Coluna estreita><OssoPlaca><Osso l="72%" /><Osso l="60%" /><Osso l="66%" /></OssoPlaca></Coluna>
        </Duas>
        <QuemSomos />
      </TelaCarregando>
    );
  }
  if (!plano) {
    return (
      <Tela>
        <Titulo>Plano</Titulo>
        <Aviso texto={erro} />
      </Tela>
    );
  }
  if (!plano.mostrar) {
    return (
      <Tela>
        <Titulo>Plano</Titulo>
        <Texto apoio>Esta conta não tem plano.</Texto>
      </Tela>
    );
  }

  const p = plano.patrocinio;
  const coberto = !!p?.pago && !p.fim;
  const porOutro = coberto && plano.situacao !== 'Assinada'; // nada a pagar nem a escolher (#119)
  const patrocinar = (acao: string, corpo = {}) => agir(() => chamar(`rota.nucleo.plano.${acao}`, corpo));
  const dias = plano.situacao === 'Em teste' ? diasAte(plano.teste_ate!) : 0;
  const testando = plano.situacao === 'Em teste' && dias > 0 && !porOutro;
  const escolher = plano.ligada && plano.situacao !== 'Assinada' && !coberto;
  const cobrancas = plano.situacao === 'Em teste' ? [] : plano.cobrancas!;
  const vencida = plano.situacao === 'Assinada' ? maisAntiga(cobrancas, 'Vencida') : undefined;
  const proxima = plano.situacao === 'Assinada' ? maisAntiga(cobrancas, 'Pendente') : undefined;
  const pago = !vencida && !plano.bloqueio && cobrancas.some((c) => c.situacao === 'Paga');
  // O título diz a situação, como no protótipo; o selo repete com cor, ícone e palavra.
  const [titulo, selo] =
    porOutro ? ['Seu plano está pago', <Selo texto="Pago" tom="ok" />]
    : plano.situacao === 'Em teste' ? [dias === 0 ? 'Seu teste acabou' : dias === 1 ? 'Falta 1 dia de teste' : `Faltam ${dias} dias de teste`, <Selo texto="Teste grátis" tom="info" icone="timer" />]
    : plano.situacao === 'Cancelada' ? ['Plano cancelado', <Selo texto="Cancelado" tom="neutro" icone="ban" />]
    : vencida ? ['Sua mensalidade venceu', <Selo texto="Atrasado" tom="erro" />]
    : pago ? ['Seu plano está em dia', <Selo texto="Pago" tom="ok" />]
    : ['Plano assinado', plano.bloqueio ? <Selo texto="Falta pagar" tom="aviso" /> : <Selo texto="Assinado" tom="ok" />]; // prettier-ignore
  const porCiclo = (valor: number, c: string) => `${real(valor)} por ${c === 'Anual' ? 'ano' : 'mês'}`;
  const caminhoes: [string, string][] = plano.fixo ? [] : [['Caminhões', String(plano.veiculos)]];
  const destaque = vencida ?? proxima;
  const forma = [...cobrancas].sort((a, b) => b.vencimento.localeCompare(a.vencimento)).find((c) => c.forma)?.forma; // a mais nova que já tem uma
  const fala = [
    `${titulo}.`,
    porOutro && `${p!.quem} paga o seu plano.`,
    testando && `Ele acaba em ${data(plano.teste_ate!)}. Se você não assinar, nada é cobrado.`,
    destaque && `${vencida ? 'Venceu em' : 'A próxima cobrança é em'} ${data(destaque.vencimento)}.`,
    plano.bloqueio,
    plano.emite_ate && `Você ainda emite até ${data(plano.emite_ate)}.`,
    !porOutro && plano.situacao === 'Cancelada' && 'Não há cobrança nova. Suas Notas continuam aqui.',
  ].filter(Boolean).join(' ');

  return (
    <Chegou><Tela>
      <Chamada titulo={titulo} fala={fala}>
        <View style={{ alignSelf: 'flex-start' }}>{selo}</View>
      </Chamada>
      <Aviso texto={erro} />
      <Aviso texto={aviso} tom="ok" />
      <Duas>
        <Coluna>
          {(!!p || !!plano.convites?.length) && (
            <Placa titulo="Quem paga o seu plano">
              {!!p?.ativa && (
                <Texto>
                  {p.pago
                    ? `${p.quem} paga o seu plano a partir de ${data(p.inicio)}. Você não paga nada, e quem paga vê só o seu nome e até quando você está coberto.`
                    : `${p.quem} vai pagar o seu plano a partir de ${data(p.inicio)}. A cobertura só começa quando o pagamento for feito, e aí avisamos por e-mail.`}
                </Texto>
              )}
              {!!p?.fim && (
                <Aviso
                  texto={[
                    p.venceu_em && `A cobrança de quem paga venceu em ${data(p.venceu_em)} e não foi paga.`,
                    `A cobertura de ${p.quem} vale até ${data(p.fim)}.`,
                    `Para não parar de emitir, assine o seu próprio plano até ${data(p.assumir_ate ?? p.fim)}.`,
                    'Você não paga nada do que ficou em aberto por quem pagava.',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                />
              )}
              {!!p?.ativa && (
                <>
                  {p.pago && !p.fim && <Texto apoio>Saindo, você continua coberto até o fim do que já está pago.</Texto>}
                  <Botao e={botoes} secundario texto="Sair do patrocínio" acao={() => patrocinar('sair_do_patrocinio')} />
                </>
              )}
              {plano.convites?.map((c) => (
                <Fragment key={c.name}>
                  <Texto>
                    {`${c.quem} quer pagar o seu plano. Aceitando, você não paga nada, e quem paga vê só o seu nome e até quando você está coberto. Você pode sair quando quiser.`}
                  </Texto>
                  <Botao e={botoes} texto={`Aceitar que ${c.quem} pague`} acao={() => patrocinar('aceitar_patrocinio', { convite: c.name })} />
                  <Botao e={botoes} secundario texto={`Recusar ${c.quem}`} acao={() => patrocinar('recusar_patrocinio', { convite: c.name })} />
                </Fragment>
              ))}
            </Placa>
          )}
          {(!porOutro || !!plano.bloqueio) && (
          <Placa>
            {testando && <Text style={[e.forte, e.numero]}>{`Acaba em ${data(plano.teste_ate!)}`}</Text>}
            {testando && !!plano.teste_dias && (
              <View style={{ gap: 6 }}>
                <View style={estilos.trilho}><View style={[estilos.usado, { width: `${Math.min(100, Math.round((100 * (plano.teste_dias - dias)) / plano.teste_dias))}%` }]} /></View>
                <Texto apoio>{`${plano.teste_dias - dias} de ${plano.teste_dias} dias usados`}</Texto>
              </View>
            )}
            {!!plano.emite_ate && (
              <View>
                <Texto apoio>Você ainda emite até</Texto>
                <Text style={e.valor}>{data(plano.emite_ate)}</Text>
              </View>
            )}
            {destaque && (
              <View>
                <Texto apoio>{vencida ? 'Venceu em' : 'Próxima cobrança'}</Texto>
                <Text style={e.valor}>{data(destaque.vencimento)}</Text>
              </View>
            )}
            {!!plano.bloqueio && <Texto>{plano.bloqueio}</Texto>}
            {!plano.ligada && <Texto>A assinatura ainda não está aberta. Enquanto isso, a emissão segue liberada.</Texto>}
            {testando && plano.ligada && (
              <Texto>{`Você não informou cartão. Se não assinar, nada é cobrado: a emissão para depois de ${data(plano.teste_ate!)} e as Notas continuam aqui.`}</Texto>
            )}
            {plano.situacao === 'Assinada' && (
              <>
                <Dados linhas={[['Valor', porCiclo(plano.valor!, plano.ciclo!)], ...(forma ? [['Forma', forma] as [string, string]] : []), ...caminhoes, ...(vencida && plano.bloqueio ? [['Depois de pagar', 'O mês recomeça no dia do pagamento'] as [string, string]] : [])]} />
                {plano.link ? (
                  <>
                    <Botao e={botoes} icone="receipt" texto="Pagar agora" acao={() => pagar(plano.link!)} />
                    <Texto apoio>Pix, boleto ou cartão, na página de pagamento do Asaas.</Texto>
                  </>
                ) : (
                  // O Asaas gera a cobrança 40, 14 ou 7 dias antes do vencimento; o link chega depois, pelo webhook.
                  <Texto apoio>A cobrança aparece aqui quando o Asaas gerar, antes do vencimento.</Texto>
                )}
                {plano.gestor && !cancelando && !vencida && <Botao e={botoes} secundario texto="Mudar a forma de pagar" acao={mudarForma} />}
                {plano.gestor && !cancelando && <Botao e={botoes} secundario texto="Cancelar o plano" acao={() => setCancelando(true)} />}
              </>
            )}

            {escolher && (
              <View style={[e.pilha, (dias > 0 || !!plano.bloqueio) && estilos.regua]}>
                <Text role="heading" aria-level={2} style={e.tituloPlaca}>
                  {plano.situacao === 'Cancelada' ? 'Quer voltar?' : 'Assinar'}
                </Text>
                <View role="radiogroup" aria-label="Como pagar" style={estilos.ciclos}>
                  {(['Mensal', 'Anual'] as const).map((c) => (
                    <Pressable key={c} role="radio" aria-checked={ciclo === c} onPress={() => setCiclo(c)} style={[estilos.ciclo, ciclo === c && estilos.marcado]}>
                      <Text style={[e.forte, ciclo === c && estilos.textoMarcado]}>{c === 'Mensal' ? 'Por mês' : 'Por ano'}</Text>
                    </Pressable>
                  ))}
                </View>
                <Dados
                  linhas={[
                    ['Valor', porCiclo(ciclo === 'Mensal' ? plano.mensal! : plano.anual!, ciclo)],
                    ...(dias > 0 ? [['Primeira cobrança', `Só depois de ${data(plano.teste_ate!)}`] as [string, string]] : []),
                    ...caminhoes,
                  ]}
                />
                {plano.gestor ? (
                  <>
                    {plano.reassinatura && (
                      // Rascunho: texto sujeito à revisão jurídica (#90).
                      <Texto apoio>
                        Assinando de novo, a emissão volta quando a primeira cobrança for paga, e cancelar não devolve o que foi
                        pago: você usa até o fim do período pago.
                      </Texto>
                    )}
                    <Botao e={botoes} texto={plano.situacao === 'Cancelada' ? 'Assinar de novo' : 'Assinar'} acao={() => void assinar()} ocupado={assinando} />
                    <Texto apoio>Pix, boleto ou cartão, na página de pagamento do Asaas.</Texto>
                    {dias > 0 && (
                      <Recolhido titulo="Não vou assinar">
                        <Texto>{`Não precisa fazer nada. O teste acaba sozinho em ${data(plano.teste_ate!)} e nada é cobrado.`}</Texto>
                        <Lembretes itens={[NOTAS_FICAM, 'Você pode assinar depois, quando quiser']} />
                      </Recolhido>
                    )}
                  </>
                ) : (
                  <Texto apoio>Só o Gestor da Empresa assina o plano.</Texto>
                )}
              </View>
            )}
          </Placa>
          )}

          {cancelando && plano.situacao === 'Assinada' && (
            <Placa titulo="Cancelar o plano?">
              <Lembretes itens={[NOTAS_FICAM, 'MDF-e aberto pode ser encerrado']} />
              {/* Rascunho: textos sujeitos à revisão jurídica (#90). */}
              {!!plano.devolucao_ate && (
                <Texto apoio>{`Cancelando até ${data(plano.devolucao_ate)}, pedimos a devolução de tudo o que foi pago.`}</Texto>
              )}
              {plano.reassinatura && <Texto apoio>Cancelando, você usa até o fim do período pago, sem devolução automática.</Texto>}
              <Botao e={botoes} secundario texto="Sim, cancelar" acao={() => agir(() => chamar('rota.nucleo.plano.cancelar', {})).then(() => setCancelando(false))} />
              <Botao e={botoes} secundario texto="Manter o plano" acao={() => setCancelando(false)} />
            </Placa>
          )}

          {cobrancas.length > 0 && (
            <Placa titulo="Cobranças">
              <Lista>
                {cobrancas.map((c, i) => (
                  <View key={i} style={e.pilha}>
                    <View style={e.entre}>
                      <Text style={[e.forte, e.numero]}>{data(c.vencimento)}</Text>
                      <Text style={[e.texto, e.numero]}>{c.forma ? `${real(c.valor)}, ${c.forma}` : real(c.valor)}</Text>
                      <Selo texto={c.situacao} tom={TOM_DA_COBRANCA[c.situacao] ?? 'neutro'} icone={c.situacao === 'Removida' ? 'ban' : undefined} />
                    </View>
                    {!!c.devolucao_link && c.situacao === 'Devolução pedida' && (
                      <>
                        {/* Rascunho: texto sujeito à revisão jurídica (#90). */}
                        <Texto apoio>
                          Boleto: a devolução só começa depois que você informar os dados bancários na página do Asaas.
                        </Texto>
                        <Botao e={botoes} secundario texto="Informar dados para a devolução" acao={() => pagar(c.devolucao_link!)} />
                      </>
                    )}
                  </View>
                ))}
              </Lista>
            </Placa>
          )}
        </Coluna>

        <Coluna estreita>
          {plano.bloqueio ? (
            <Placa titulo="O que você ainda faz">
              <Lembretes itens={['Encerrar o MDF-e depois de descarregar', 'Cancelar Nota dentro do prazo', 'Baixar PDF e XML']} />
              <Text role="heading" aria-level={2} style={e.tituloPlaca}>O que parou</Text>
              <Lembretes nao itens={['Criar e emitir Nota nova']} />
              {plano.situacao === 'Cancelada' && <BotaoLink secundario href="/notas" icone="download" texto="Baixar as Notas" />}
            </Placa>
          ) : (
            <Placa titulo="O que o plano cobre">
              <Lembretes itens={[plano.fixo ? 'Notas sem limite, com valor fixo para a Empresa sem caminhão' : `Notas sem limite, com ${plano.veiculos} ${plano.veiculos === 1 ? 'caminhão' : 'caminhões'}`, 'PDF e XML guardados']} />
              <Texto apoio>Não cobre o certificado A1, que você compra na certificadora.</Texto>
            </Placa>
          )}
        </Coluna>
      </Duas>
      <QuemSomos />
    </Tela></Chegou>
  );
}

const NOTAS_FICAM = 'Suas Notas continuam aqui, para abrir e baixar';
const maisAntiga = (cobrancas: Cobranca[], situacao: string) =>
  cobrancas.filter((c) => c.situacao === situacao).sort((a, b) => a.vencimento.localeCompare(b.vencimento))[0];

// Situações da Cobranca da Assinatura, com cor, ícone e palavra (a regra dos três sinais).
const TOM_DA_COBRANCA: Record<string, Tom> = { Paga: 'ok', Pendente: 'aviso', Vencida: 'erro', 'Devolução pedida': 'info' };

const estilos = StyleSheet.create({
  trilho: { height: 10, borderRadius: raio.redondo, backgroundColor: cor.placa2, overflow: 'hidden' },
  usado: { height: '100%', borderRadius: raio.redondo, backgroundColor: cor.acao },
  regua: { borderTopWidth: 1, borderTopColor: cor.linha, paddingTop: espaco.placa },
  ciclos: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  ciclo: { minHeight: alvo.minimo, paddingHorizontal: 18, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.linha, alignItems: 'center', justifyContent: 'center' },
  marcado: { backgroundColor: cor.tinta, borderColor: cor.tinta },
  textoMarcado: { color: cor.fundo },
});
