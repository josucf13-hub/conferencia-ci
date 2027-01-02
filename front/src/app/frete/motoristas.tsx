// Os motoristas de quem tem os caminhões (#112): cadastro, convite por e-mail, a marca "empregado" e, na Empresa, o
// teto da jornada deles. API: rota.nucleo.motorista e rota.frete.agenda.salvar_jornada.
import { useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Bloco, Carregando, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { FECHADO } from '../../frete';
import { Aviso, botoes, Colunas, daEscolha, e, Marcar, Placa, Recolhido, Selo, Tela, Texto, Titulo, useLargo, Vazio, Voltar } from '../../pecas';
import { useAoVoltar } from '../../reler';
import { alvo, cor } from '../../tema';
import * as br from '../../formatos';

const API = 'rota.nucleo.motorista.';
type Motorista = {
  name: string; nome: string; cpf: string; celular?: string | null; email?: string | null; empregado: number; situacao: 'Sem convite' | 'Convidado' | 'Ativo'; convite_vencido: boolean;
};
type Frota = { motoristas: Motorista[]; aviso?: string | null; empresa: boolean };
const NOVO = { nome: '', cpf: '', celular: '', email: '', empregado: 0 };
// `era`: a marca gravada, para saber quando ela está saindo. `confirmo` só vale para esta mudança.
type Campos = typeof NOVO & { motorista?: string; era?: Motorista; confirmo?: boolean };

const VINCULO = { '0': 'Dirige, mas não é empregado', '1': 'É empregado, com carteira assinada' };

type Tom = 'ok' | 'aviso';
/** Quem pede alguma coisa vem primeiro: o convite que venceu, quem está sem convite, quem ainda não respondeu. */
const situacao = (m: Motorista): [number, string, Tom, string] =>
  m.situacao === 'Ativo' ? [3, 'Já entra no app', 'ok', '']
    : m.situacao === 'Sem convite' ? [1, 'Sem convite', 'aviso', 'Ainda sem convite.']
      : m.convite_vencido ? [0, 'Convite venceu', 'aviso', 'O convite venceu. Reenvie.'] : [2, 'Esperando resposta', 'aviso', 'Convite enviado, esperando a resposta.'];

/** Deixar de ser empregado, pela marca, pelo CPF trocado ou pela saída da frota, pede sempre a mesma confirmação. */
function NaoEMaisEmpregado({ nome, confirmo, mudar }: { nome: string; confirmo?: boolean; mudar: (v: boolean) => void }) {
  return (
    <Aviso
      tom="aviso"
      texto={`Só tire a marca se ${nome} não é mais empregado. Quem continua empregado não vira contratado só no papel: a CLT, no art. 9º, diz que "Serão nulos de pleno direito os atos praticados com o objetivo de desvirtuar, impedir ou fraudar a aplicação dos preceitos contidos na presente Consolidação." Fica registrado quem confirmou e quando.`}
    >
      <Marcar texto={`Confirmo que ${nome} não é mais empregado`} marcado={!!confirmo} mudar={mudar} />
    </Aviso>
  );
}

export default function Motoristas() {
  const { f } = useLocalSearchParams<{ f?: string }>(); // veio da escolha de quem leva este Frete
  const [tela, setTela] = useState<Frota>();
  const [campos, setCampos] = useState<Campos>(); // aberto: o cadastro de um novo ou, com `motorista`, a mudança de um da lista
  const [saindo, setSaindo] = useState<{ name: string; confirmo?: boolean }>();
  const [horas, setHoras] = useState('');
  const [aviso, setAviso] = useState('');
  const [falhou, setFalhou] = useState('');
  // Cada recusa aparece onde a pessoa tocou: no cadastro, na linha do motorista ou na jornada.
  const cadastro = useAcao();
  const daLinha = useAcao();
  const daJornada = useAcao();
  const [linha, setLinha] = useState('');
  const ocupado = cadastro.ocupado || daLinha.ocupado || daJornada.ocupado;
  const vez = useRef(0); // só vale a última resposta do servidor
  const largo = useLargo();

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lida: Frota = await chamar(`${API}da_frota`);
      if (minha !== vez.current) return;
      setTela(lida);
      setFalhou('');
    } catch (motivo) {
      if (minha !== vez.current) return;
      const { message } = motivo as Error;
      setFalhou(message);
      if (message === FECHADO) setTela(undefined);
    }
  }, []);
  useAoVoltar(ler);
  const fazer = (acao: 'salvar' | 'convidar' | 'remover', corpo: Record<string, unknown>, feito: string) =>
    (acao === 'salvar' ? cadastro : daLinha).agir(async () => {
      setLinha(String(corpo.motorista ?? ''));
      setAviso('');
      const nova: Frota = await chamar(API + acao, corpo);
      vez.current++;
      setTela(nova);
      setAviso(feito);
      if (acao === 'salvar') setCampos(undefined);
    });
  const editar = (m: Motorista) => setCampos({ motorista: m.name, nome: m.nome, cpf: m.cpf, celular: m.celular ?? '', email: m.email ?? '', empregado: m.empregado, era: m });
  const remover = (m: Motorista) =>
    fazer('remover', { motorista: m.name, ...(m.empregado && { nao_e_mais_empregado: !!saindo?.confirmo }) }, 'Motorista removido. Ele não vê mais as suas Viagens.');
  const salvarJornada = () =>
    daJornada.agir(async () => {
      setAviso('');
      const { jornada } = await chamar('rota.frete.agenda.salvar_jornada', { horas: Number(horas.replace(',', '.')) || 0 });
      setAviso(`A agenda dos seus motoristas empregados usa ${String(jornada).replace('.', ',')} horas por dia.`);
    });

  const motoristas = [...(tela?.motoristas ?? [])].sort((a, b) => situacao(a)[0] - situacao(b)[0]);
  const vazia = !!tela && !motoristas.length;
  const mudando = campos?.motorista && motoristas.some((m) => m.name === campos.motorista) ? campos : undefined;
  const novo = campos && !campos.motorista ? campos : vazia ? NOVO : undefined;
  const formulario = (x: Campos) => (
    <Formulario
      campos={x} mudar={setCampos} empresa={!!tela?.empresa} ocupado={ocupado} erro={cadastro.erro}
      salvar={(corpo) => fazer('salvar', corpo, 'Motorista salvo.')} cancelar={vazia ? undefined : () => setCampos(undefined)}
    />
  );
  return (
    <Tela>
      {!!f && falhou !== FECHADO && <Voltar href={{ pathname: '/frete/atribuir', params: { f } }} texto="Voltar a Quem vai levar" />}
      <Titulo>Meus motoristas</Titulo>
      <Aviso texto={falhou || (motoristas.some((m) => m.name === linha) ? '' : daLinha.erro)} />
      <Aviso tom="ok" texto={aviso} />
      {!tela && !falhou && <Carregando oque="Buscando os seus motoristas"><Bloco /><OssoPlaca><OssoLinhas n={3} selo /></OssoPlaca></Carregando>}
      {!tela && !!falhou && falhou !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={ler} />}
      {!!tela && (
        <>
          <Aviso tom="aviso" texto={tela.aviso ?? ''} />
          {vazia && <Vazio titulo="Nenhum motorista ainda" texto="Cadastre quem dirige para você e mande o convite. Depois, você escolhe quem leva cada Viagem." />}
          {!mudando && !novo && <View style={largo && s.curto}><Botao e={botoes} icone="plus" texto={tela.aviso ? 'Cadastrar outro motorista' : 'Convidar outro motorista'} acao={() => setCampos(NOVO)} /></View>}
          {!!novo && <Placa titulo="Novo motorista">{!tela.aviso && <Texto apoio>Primeiro salve o cadastro. Depois, o app manda o convite por e-mail.</Texto>}{formulario(novo)}</Placa>}
          {!vazia && (
            <Placa titulo="Motoristas">
              <View>
                {largo && (
                  <Colunas de={[['Motorista', s.nome], ['Situação', s.situacao], ['Vínculo', s.vinculo]]} />
                )}
                {motoristas.map((m, i) => (
                  <View key={m.name} role="article" aria-label={m.nome} style={[s.linha, (largo || i > 0) && e.fio, !largo && i === 0 && e.primeiro, i === motoristas.length - 1 && e.ultimo]}>
                    <UmMotorista
                      m={m} largo={largo} convida={m.situacao !== 'Ativo' && !tela.aviso} ocupado={ocupado}
                      convidar={() => fazer('convidar', { motorista: m.name }, 'Convite enviado por e-mail. Ele vale por 3 dias.')} mudar={() => editar(m)}
                      remover={() => (m.empregado && saindo?.name !== m.name ? setSaindo({ name: m.name }) : void remover(m))}
                    />
                    {linha === m.name && <Aviso texto={daLinha.erro} />}
                    {saindo?.name === m.name && <NaoEMaisEmpregado nome={m.nome} confirmo={saindo.confirmo} mudar={(confirmo) => setSaindo({ name: m.name, confirmo })} />}
                    {mudando?.motorista === m.name && formulario(mudando)}
                  </View>
                ))}
              </View>
            </Placa>
          )}
          <Texto apoio>O motorista entra com o CPF dele, aceita a Viagem e registra as Paradas. Ele não emite Nota nem vê valores. A exceção é o DACTE, que mostra o valor do frete: ele abre só para a fiscalização, e você vê quem abriu e quando.</Texto>
          {tela.empresa && (
            <Placa>
              <Recolhido titulo="Jornada dos empregados" nivel={2}>
                <Texto apoio>A agenda usa o limite da lei. Se a sua convenção ou o seu contrato pede menos, diga aqui. Em branco, vale o limite da lei.</Texto>
                <View style={[e.pilha, s.leitura]}>
                  <Campo e={botoes} rotulo="Horas por dia" valor={horas} mudar={setHoras} keyboardType="decimal-pad" />
                  <Aviso texto={daJornada.erro} />
                  <Botao e={botoes} secundario texto="Salvar a jornada" ocupado={ocupado} acao={salvarJornada} />
                </View>
              </Recolhido>
            </Placa>
          )}
        </>
      )}
    </Tela>
  );
}

type DaLinha = { m: Motorista; largo: boolean; convida: boolean; ocupado: boolean; convidar: () => void; mudar: () => void; remover: () => void };
function UmMotorista({ m, largo, convida, ocupado, convidar, mudar, remover }: DaLinha) {
  const [, palavra, tom, frase] = situacao(m);
  const vinculo = m.empregado ? 'Empregado' : 'Não é empregado';
  const convite = m.situacao === 'Convidado' ? ['Reenviar o convite', `Reenviar o convite a ${m.nome}`] : ['Convidar', `Convidar ${m.nome}`];
  const acoes = (
    <View style={s.botoes}>
      {convida && <Botao e={emLinha} secundario texto={convite[0]} nome={convite[1]} ocupado={ocupado} acao={convidar} />}
      <Botao e={emLinha} secundario texto="Mudar" nome={`Mudar ${m.nome}`} ocupado={ocupado} acao={mudar} />
      <Botao e={emLinha} secundario texto="Remover" nome={`Remover ${m.nome}`} ocupado={ocupado} acao={remover} />
    </View>
  );
  if (largo)
    return (
      <>
      <View style={e.linhaTabela}>
        <View style={s.nome}>
          <Text style={e.forte}>{m.nome}</Text>
          {!!(m.email || m.celular) && <Text style={e.apoio}>{m.email || br.telefone(m.celular)}</Text>}
        </View>
        <View style={s.situacao}><Selo texto={palavra} tom={tom} /></View>
        <Text style={[e.texto, s.vinculo]}>{vinculo}</Text>
      </View>
      {acoes}
      </>
    );
  return (
    <>
      <View style={e.entre}>
        <Text style={[e.forte, e.divideLinha]}>{m.nome}</Text>
        <Selo texto={palavra} tom={tom} />
      </View>
      <Texto apoio>{[frase, `${vinculo}.`].filter(Boolean).join(' ')}</Texto>
      {acoes}
    </>
  );
}

type DoFormulario = { campos: Campos; mudar: (c: Campos) => void; empresa: boolean; ocupado: boolean; erro: string; salvar: (corpo: Record<string, unknown>) => void; cancelar?: () => void };
/** O cadastro de um motorista novo ou, na linha da pessoa, a mudança do que está gravado. */
function Formulario({ campos, mudar, empresa, ocupado, erro, salvar, cancelar }: DoFormulario) {
  const { era, confirmo, ...dados } = campos;
  const tirando = !!era?.empregado && (!campos.empregado || campos.cpf.replace(/\D/g, '') !== era.cpf);
  return (
    <View style={[e.pilha, s.leitura]}>
      <Campo e={botoes} rotulo="Nome do motorista" valor={campos.nome} mudar={(nome) => mudar({ ...campos, nome })} autoCapitalize="words" />
      <Campo e={botoes} rotulo="CPF do motorista" formato="cpf" valor={campos.cpf} mudar={(cpf) => mudar({ ...campos, cpf })} />
      <Campo e={botoes} rotulo="Celular (WhatsApp)" formato="celular" valor={campos.celular} mudar={(celular) => mudar({ ...campos, celular })} />
      <Campo e={botoes} rotulo="E-mail do motorista" valor={campos.email} mudar={(email) => mudar({ ...campos, email })} autoCapitalize="none" keyboardType="email-address" />
      <Escolha e={daEscolha} rotulo="Vínculo" opcoes={VINCULO} valor={String(campos.empregado)} mudar={(v) => mudar({ ...campos, empregado: Number(v) })} />
      {!!campos.empregado && (
        <Texto apoio>
          {`A jornada dele segue a CLT.${empresa ? ' E a sua Empresa não contrata nem subcontrata esta pessoa como Caminhoneiro, nem pelo CNPJ dela.' : ''} Só você, a pessoa e a nossa equipe veem esta marca, e ela pode pedir revisão. Compartilhar a localização no trajeto é escolha dela: você não pode exigir isso pelo app.`}
        </Texto>
      )}
      {tirando && <NaoEMaisEmpregado nome={era.nome} confirmo={confirmo} mudar={(v) => mudar({ ...campos, confirmo: v })} />}
      <Aviso texto={erro} />
      <Botao e={botoes} texto="Salvar motorista" ocupado={ocupado} acao={() => salvar({ ...dados, ...(tirando && { nao_e_mais_empregado: !!confirmo }) })} />
      {!!cancelar && <Botao e={botoes} secundario texto={campos.motorista ? 'Cancelar a mudança' : 'Fechar o cadastro'} acao={cancelar} />}
    </View>
  );
}

const s = StyleSheet.create({
  linha: { gap: 10, paddingVertical: 14 },
  curto: { alignSelf: 'flex-start' }, // no computador o botão tem a largura do texto
  leitura: { width: '100%', maxWidth: 600 },
  nome: { flex: 1, minWidth: 0 },
  situacao: { width: 200 },
  vinculo: { width: 150 },
  botoes: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 20 },
});
/** As ações de cada linha, em texto, com o alvo de 48: o botão cheio é o de convidar outro. */
const emLinha = {
  ...botoes,
  botaoSecundario: { minHeight: alvo.minimo, justifyContent: 'center' },
  textoSecundario: { ...botoes.textoSecundario, color: cor.acao, textDecorationLine: 'underline' },
};
