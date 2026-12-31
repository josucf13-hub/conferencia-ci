// Eu, no desenho aprovado (emi-eu): quem emite e se pode emitir, o que falta para emitir, o que entra em toda Nota,
// os avisos (o lembrete do MDF-e, #61, e o WhatsApp, #76) e excluir a conta (#72). Só mostra dados que o servidor
// já devolve: meu_cadastro e a prontidão (rota/emissor/prontidao.py).
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { buscar, chamar } from '../api';
import { compartilhar } from '../compartilhar';
import { Botao } from '../componentes';
import { desligar } from '../localizacao';
import { LinksLegais } from '../links-legais';
import { MARCA } from '../marca';
import { ParaEmitir, useParaEmitir } from '../para-emitir';
import { ProtecaoPin } from '../pin';
import { linhaDoPlano, type Plano } from '../linha-do-plano';
import { apagarTudo } from '../rascunho-guardado';
import { Aviso, Chave, botoes, Coluna, data, documento, Duas, e, inteiro, LinhaLink, Lista, Placa, Selo, Tela, Texto, Titulo, useLargo } from '../pecas';
import { SeletorDePapel } from '../seletor-de-papel';
import { encerrarSessao, irParaEntrar } from '../servidor';
import { useVez } from '../sinal';
import { alvo, cor, letra, tamanho } from '../tema';
import { porque } from '../mensagem';
import * as br from '../formatos';

const API = 'rota.nucleo.cadastro';
type Cadastro = {
  caminhoneiro: { nome?: string; cpf?: string; rntrc?: string; pix?: string; lembrete_mdfe: number; whatsapp_aceito?: number } | null;
  veiculos?: { tipo: string; placa: string }[];
  apolice?: { seguradora?: string; apolice?: string } | null;
  whatsapp_ligado?: number;
};
type Exclusao = { apaga?: string[]; fica?: string[]; pendencias?: string[] };

export default function Eu() {
  const para = useParaEmitir();
  const { posso, erro, setErro } = para;
  const [cadastro, setCadastro] = useState<Cadastro>();
  const vez = useVez();
  const [aviso, setAviso] = useState('');
  const [exclusao, setExclusao] = useState<Exclusao>();
  const [confirmando, setConfirmando] = useState(false);
  const [perdeu, setPerdeu] = useState(false);
  const largo = useLargo();

  const [plano, setPlano] = useState<Plano>();
  const { sair: pediuSair } = useLocalSearchParams<{ sair?: string }>(); // o Sair do menu do computador
  const [saindo, setSaindo] = useState(false);
  useEffect(() => setSaindo(Boolean(pediuSair)), [pediuSair]);
  useEffect(() => {
    chamar(`${API}.meu_cadastro`).then(setCadastro, (e) => setErro(porque(e)));
    chamar('rota.nucleo.plano.meu_plano').then(setPlano, () => undefined);
  }, [vez]);
  // Sair (Frappe): a sessão acaba no servidor, e os rascunhos e os PDF guardados saem deste aparelho.
  const sair = () =>
    agir(async () => {
      const resposta = await buscar('', undefined, encerrarSessao);
      if (!resposta.ok) throw new Error('Não deu para sair. Tente de novo.');
      await desligar().catch(() => {}); // para a localização no trajeto antes de apagar o que ela guardou
      await apagarTudo();
      irParaEntrar();
    });

  const mudar = (ligado: boolean) =>
    chamar(`${API}.mudar_lembrete`, { ligado: ligado ? 1 : 0 }).then(setCadastro, (e) => setErro(porque(e)));
  const aceitar = (aceito: boolean) =>
    chamar(`${API}.mudar_whatsapp`, { aceito: aceito ? 1 : 0 }).then(setCadastro, (e) => setErro(porque(e)));

  const agir = (acao: () => Promise<unknown>) => {
    setErro('');
    setAviso('');
    return acao().catch((e) => setErro(porque(e)));
  };
  const bloquear = () =>
    agir(async () => {
      await chamar('rota.nucleo.aparelho.perdi', {});
      setPerdeu(false);
      setAviso('Pronto. Nenhum aparelho emite pela sua conta, e os outros saíram dela. Para emitir daqui, registre este aparelho em Documentos ou na Empresa.');
    });
  const verExclusao = async () => setExclusao(await chamar('rota.nucleo.conta.antes_de_excluir'));
  const baixarZip = () =>
    agir(async () => {
      const zip = await compartilhar('/api/method/rota.emissor.notas.zip_da_conta', 'minhas-notas.zip', 'application/zip');
      if (zip === 'baixado') setAviso('minhas-notas.zip baixado.');
      await verExclusao(); // o ZIP baixado tira a pendência
    });
  const baixarDados = () =>
    agir(async () => {
      const dados = await compartilhar('/api/method/rota.nucleo.meus_dados.baixar', 'meus-dados.html', 'text/html');
      if (dados === 'baixado') setAviso('meus-dados.html baixado.');
    });
  const excluir = () =>
    agir(async () => {
      await chamar('rota.nucleo.conta.excluir', {});
      await desligar().catch(() => {}); // para a localização no trajeto antes de apagar o que ela guardou
      await apagarTudo();
      setExclusao(undefined);
      setCadastro(undefined);
      setAviso('Conta excluída. Para usar o app de novo, entre com o CPF: a conta começa do zero.');
    });

  const eu = cadastro?.caminhoneiro;
  const cnpj = posso?.emitente?.cnpj;
  const placas = (tipo: string) => (cadastro?.veiculos ?? []).filter((v) => v.tipo === tipo).map((v) => br.placa(v.placa));
  const [tracao, reboques] = [placas('Tração'), placas('Reboque')];
  const caminhao = [tracao.join(', '), reboques.length && `com ${reboques.length > 1 ? 'os reboques' : 'o reboque'} ${reboques.join(', ')}`]
    .filter(Boolean)
    .join(', ');
  const seguro = cadastro?.apolice;
  // Só diz que pode com tudo em dia e por este aparelho; sem saber do aparelho, não diz nada.
  const selo = !posso?.pode ? 'Falta para emitir' : para.esteEmite ? 'Pode emitir' : para.esteEmite === false ? 'Emite em outro aparelho' : '';
  const doPlano = plano?.mostrar && plano.ligada ? linhaDoPlano(plano) : { titulo: 'Plano' };

  return (
    <Tela>
      <View style={estilos.topo}>
        <View style={estilos.quem}>
          <Titulo>{eu?.nome || posso?.emitente?.razao_social || 'Eu'}</Titulo>
          {cnpj ? <Texto apoio>CNPJ {documento(cnpj)}</Texto> : eu?.cpf ? <Texto apoio>CPF {documento(eu.cpf)}</Texto> : null}
        </View>
        {posso && selo ? <Selo texto={selo} tom={selo === 'Pode emitir' ? 'ok' : 'aviso'} /> : null}
      </View>
      {largo && <SeletorDePapel />}
      <Aviso texto={erro} />
      <Duas>
        <Coluna>
          <Placa titulo="Para emitir">
            <ParaEmitir de={para} />
          </Placa>
          <Placa titulo="O que entra em toda Nota">
            {/* Cada linha abre Documentos, onde estes dados mudam. */}
            {eu ? (
              <Lista>
                <LinhaLink icone="truck" titulo="Caminhão" sub={caminhao || 'Nenhum cadastrado'} href="/documentos" />
                <LinhaLink icone="id-card" titulo="RNTRC" sub={eu.rntrc || 'Não informado'} href="/documentos" />
                <LinhaLink
                  icone="shield-check"
                  titulo="Seguro da carga"
                  sub={seguro?.seguradora ? [seguro.seguradora, seguro.apolice && `apólice ${seguro.apolice}`].filter(Boolean).join(', ') : 'Não informado'}
                  href="/documentos"
                />
                <LinhaLink icone="banknote" titulo="Onde você recebe" sub={eu.pix ? `PIX ${eu.pix}` : 'Não informado'} href="/documentos" />
                <LinhaLink icone="file-pen" titulo="Dados do emitente" sub="Regime, inscrição estadual e numeração" href="/documentos" />
              </Lista>
            ) : cadastro ? (
              <>
                <Texto>Termine o cadastro para preencher estes dados.</Texto>
                <LinhaLink icone="pencil" titulo="Mudar estes dados" href="/documentos" />
              </>
            ) : null}
          </Placa>
        </Coluna>
        <Coluna estreita>
          <Placa titulo="Avisos e acesso">
            {cadastro && !eu ? <Texto>Termine o cadastro para escolher os lembretes.</Texto> : null}
            {eu ? (
              <View style={estilos.linha}>
                <View style={estilos.encolhe}>
                  <Text style={e.forte}>{inteiro('Lembrar de encerrar o MDF-e')}</Text>
                  <Texto apoio>No dia seguinte à emissão e no 3º dia</Texto>
                </View>
                <Chave rotulo="Lembrar de encerrar o MDF-e" ligada={Boolean(eu.lembrete_mdfe)} mudar={mudar} />
              </View>
            ) : null}
            {eu && cadastro?.whatsapp_ligado ? (
              <View style={estilos.linha}>
                <View style={estilos.encolhe}>
                  {/* Texto do aceite (#76): não muda sem a revisão jurídica. */}
                  <Texto>
                    Receber do {MARCA.nome}, no WhatsApp do seu celular, o código para entrar e os lembretes. Se o WhatsApp
                    falhar, vai por e-mail. Desligue aqui quando quiser.
                  </Texto>
                </View>
                <Chave rotulo="Receber pelo WhatsApp" ligada={Boolean(eu.whatsapp_aceito)} mudar={aceitar} />
              </View>
            ) : null}
            <ProtecaoPin />
            <Lista>
              <LinhaLink icone="receipt" {...doPlano} href="/plano" />
              <LinhaLink icone="user" titulo="Convidar contador e ver quem tem acesso" href="/contadores" />
              <LinhaLink icone="files" titulo="Sou contador" sub="Notas de quem convidou você" href="/contador" />
              <LinhaLink icone="circle-help" titulo="Pedir ajuda" sub="Fale com o suporte" href="/chamados" />
              <LinhaLink
                icone="download"
                titulo="Baixar meus dados"
                sub="Uma cópia dos seus dados pessoais"
                acao={baixarDados}
              />
            </Lista>
          </Placa>
          {/* Uma chave por app (#126): registrar o celular novo num app não tira a do outro; isto tira as duas. */}
          <Placa titulo="Perda ou roubo do celular">
            {!perdeu ? (
              <Pressable role="button" aria-label="Perdi o celular ou fui roubado" onPress={() => setPerdeu(true)} style={estilos.alvo}>
                <Text style={estilos.link}>Perdi o celular ou fui roubado</Text>
              </Pressable>
            ) : (
              <>
                <Texto>
                  Todos os aparelhos param de emitir pela sua conta, e só este continua dentro dela. Para emitir de novo, você
                  registra o aparelho com o código do e-mail e o seu PIN.
                </Texto>
                <Botao e={perigo} texto="Bloquear os aparelhos" acao={bloquear} />
              </>
            )}
          </Placa>
          <Placa titulo="Privacidade">
            <LinksLegais />
          </Placa>
          <Placa titulo="Sua conta">
            {saindo ? (
              <>
                <Text style={e.forte}>Sair deste aparelho?</Text>
                <Texto>Os rascunhos e os PDF guardados aqui são apagados. As Notas continuam na sua conta.</Texto>
                <Botao e={botoes} secundario icone="log-out" texto="Sim, sair" acao={sair} />
                <Botao e={botoes} secundario texto="Voltar" acao={() => setSaindo(false)} />
              </>
            ) : (
              <Botao e={botoes} secundario icone="log-out" texto="Sair" acao={() => setSaindo(true)} />
            )}
            {!exclusao ? (
              <Pressable role="button" aria-label="Quero excluir a conta" onPress={() => agir(verExclusao)} style={estilos.alvo}>
                <Text style={estilos.link}>Quero excluir a conta</Text>
              </Pressable>
            ) : (
              <>
                <Text style={e.forte}>É apagado na hora:</Text>
                {exclusao.apaga?.map((t) => <Texto key={t}>• {t}</Texto>)}
                <Text style={e.forte}>Fica guardado, e por quanto tempo:</Text>
                {exclusao.fica?.map((t) => <Texto key={t}>• {t}</Texto>)}
                <Pressable role="button" aria-label="Baixar o ZIP das notas" onPress={baixarZip} style={botoes.botaoSecundario}>
                  <Text style={botoes.textoSecundario}>Baixar o ZIP das notas (XML e PDF)</Text>
                </Pressable>
                {exclusao.pendencias?.length ? (
                  <>
                    <Text style={e.forte}>Antes de excluir:</Text>
                    {exclusao.pendencias.map((t) => <Texto key={t}>• {t}</Texto>)}
                  </>
                ) : !confirmando ? (
                  <Botao e={perigo} texto="Excluir a conta" acao={() => setConfirmando(true)} />
                ) : (
                  <>
                    <Text style={e.forte}>Não dá para desfazer. Excluir mesmo?</Text>
                    <Botao e={perigo} texto="Sim, excluir a conta" acao={excluir} />
                  </>
                )}
              </>
            )}
            <Aviso texto={aviso} tom="ok" />
          </Placa>
        </Coluna>
      </Duas>
    </Tela>
  );
}

const estilos = StyleSheet.create({
  // Nome e documento juntos; o selo à direita no computador e embaixo no celular, como no protótipo.
  topo: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', columnGap: 16, rowGap: 12 },
  quem: { flexShrink: 1, gap: 2 },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 16, minHeight: alvo.minimo },
  encolhe: { flex: 1, minWidth: 0 },
  // Entrar em excluir é o link de texto do protótipo, centrado na placa; o vermelho fica nos botões que excluem.
  alvo: { alignSelf: 'stretch', minHeight: alvo.minimo, alignItems: 'center', justifyContent: 'center' },
  link: { fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700', color: cor.acao, textDecorationLine: 'underline' },
});

// Os botões que excluem são os únicos vermelhos da tela, na medida do botão principal.
const perigo = StyleSheet.create({
  botao: { ...botoes.botao, backgroundColor: cor.erro },
  ocupado: { opacity: 0.6 },
  textoBotao: { ...botoes.textoBotao, color: cor.sobreErro },
});
