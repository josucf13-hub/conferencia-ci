// Empresa (#87): cadastro pelo A1, equipe com aparelhos e frota (veículos e motoristas). API em rota/nucleo/empresa.py.
import * as DocumentPicker from 'expo-document-picker';
import { Link } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { AvisoDaInscricao, doSimples, REGIME, RegimeDoSimples, semZero, TiposDoVeiculo } from '../cadastro';
import { CampoEstado } from '../cidade';
import { Botao, Campo, Escolha, estilos, Opcao, SeisNumeros } from '../componentes';
import { emNumero } from '../dinheiro';
import { LiberacaoDoCNPJ } from '../liberacao';
import { BotaoLink, data, documento, Tela } from '../pecas';
import { CampoPin, type MeuAparelho } from '../pin';
import { porque } from '../mensagem';
import { ACEITE_DO_A1, AceiteDoTeste, CaixaDoCertificado } from '../termos';
import { nomeDoCnpj } from '../preencher';
import * as br from '../formatos';

const API = 'rota.nucleo.empresa.';
type Linha = Record<string, string | number | null> & { name: string };
type Minha = {
  empresa: null | Linha;
  eu?: { papel: string; pode_emitir: number };
  veiculos?: Linha[];
  motoristas?: Linha[];
  equipe?: Linha[];
  aparelhos?: Linha[];
  certificado_validade?: string | null;
  convites: { name: string; empresa: string; papel: string }[];
};

export default function Empresa() {
  const [minha, setMinha] = useState<Minha>();
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [termo, setTermo] = useState(false);
  const [teste, setTeste] = useState<string | null>(); // o aviso do site de teste
  const [aceite, setAceite] = useState(false);
  const [noEnvio, setNoEnvio] = useState(false); // a mensagem é do envio do certificado: fica junto do botão dele
  const [pin, setPin] = useState('');
  const [codigos, setCodigos] = useState<Record<string, string>>({});
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const [dados, setDados] = useState<Record<string, string>>({});
  const [convite, setConvite] = useState<Record<string, string>>({ papel: 'Operador' });
  const [emite, setEmite] = useState(false);
  const [veiculo, setVeiculo] = useState<Record<string, string>>({ tipo: 'Tração' });
  const [motorista, setMotorista] = useState<Record<string, string>>({});
  const [aviso, setAviso] = useState('');
  const [erro, setErro] = useState('');

  async function agir(acao: () => Promise<unknown>, ok = '', envio = false) {
    setNoEnvio(envio);
    setErro('');
    setAviso('');
    try {
      await acao();
      const nova: Minha = await chamar(`${API}minha`);
      setMinha(nova);
      if (nova.empresa) setDados(semZero(Object.fromEntries(Object.entries(nova.empresa).map(([k, v]) => [k, String(v ?? '')]))));
      setAviso(ok);
    } catch (e) {
      setErro(porque(e));
    }
  }
  useEffect(() => {
    agir(async () => {
      setAparelho(await chamar('rota.nucleo.aparelho.meu_aparelho'));
      setTeste((await chamar('rota.nucleo.certificado.meu_certificado')).teste);
    });
  }, []);

  async function escolherPfx() {
    // shortcut: o base64 do seletor só existe na web, como em Documentos.
    const arquivo = (await DocumentPicker.getDocumentAsync({ base64: true })).assets?.[0];
    if (arquivo?.base64) setPfx({ nome: arquivo.name, base64: arquivo.base64.split(',').pop() as string });
  }
  // O A1 prova quem é a Empresa: o CNPJ e a razão social vêm dele, e este aparelho passa a ser o que emite.
  const cadastrar = () =>
    agir(async () => {
      if (!termo) throw new Error(ACEITE_DO_A1);
      const chave_aparelho = await chavePublica(true);
      await chamar('rota.nucleo.certificado.enviar', { pfx_secret: pfx?.base64, password: senha, chave_aparelho, pin_secret: pin || undefined, aceite_do_termo: 1, ...(teste ? { aceite_do_teste: aceite ? 1 : 0 } : {}) });
      setPfx(undefined);
      setSenha('');
      setPin('');
      await chamar(`${API}criar`, {});
    }, 'Empresa cadastrada. Complete o regime e a inscrição estadual.', true);

  const aceitar = (membro: string) =>
    agir(async () => {
      await chamar(`${API}aceitar`, { membro, codigo: codigos[membro] ?? '', chave_aparelho: await chavePublica(true), pin_secret: pin || undefined });
      setPin('');
    }, 'Você entrou na equipe.');

  const convites = !!minha?.convites.length && (
    <>
      <Text style={estilos.secao}>Convites</Text>
      {/* Este aparelho passa a emitir pela equipe; quem ligou a proteção confirma com o PIN (63d). */}
      {aparelho?.pin ? <SeisNumeros rotulo="Seu PIN" valor={pin} mudar={setPin} secreto /> : null}
      {minha.convites.map((c) => (
        <View key={c.name} style={estilos.linha}>
          <Text style={estilos.rotulo}>{`${c.empresa} convidou você como ${c.papel}.`}</Text>
          <SeisNumeros rotulo={`Código do convite da ${c.empresa}`} ajuda="Está no e-mail do convite. Não chegou? Peça ao Gestor para convidar de novo." valor={codigos[c.name] ?? ''} mudar={(v) => setCodigos({ ...codigos, [c.name]: v })} codigo />
          <Botao texto={`Aceitar o convite da ${c.empresa}`} acao={() => aceitar(c.name)} />
        </View>
      ))}
    </>
  );
  const mensagens = (
    <>
      {!!erro && (
        <Text role="alert" style={estilos.erro}>
          {erro}
        </Text>
      )}
      {!!aviso && <Text style={estilos.ajuda}>{aviso}</Text>}
    </>
  );

  if (minha && !minha.empresa) {
    return (
      <Tela estreita>
        <View>
        <Text role="heading" style={estilos.titulo}>
          Empresa
        </Text>
        {noEnvio ? null : mensagens}
        {convites}
        <Text style={estilos.secao}>Cadastrar a Empresa</Text>
        <Text style={estilos.ajuda}>Envie o certificado A1 da Empresa. Ele precisa estar no seu CPF, como responsável.</Text>
        <Botao texto={pfx ? `Arquivo: ${pfx.nome}` : 'Escolher arquivo .pfx'} acao={escolherPfx} />
        <Campo rotulo="Senha do certificado" valor={senha} mudar={setSenha} secreto />
        <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
        <AceiteDoTeste texto={teste} marcado={aceite} mudar={setAceite} />
        <CaixaDoCertificado marcado={termo} mudar={setTermo} />
        {noEnvio ? mensagens : null}
        <Botao texto="Cadastrar Empresa" acao={cadastrar} />
        </View>
      </Tela>
    );
  }
  if (!minha?.empresa) return <Tela estreita>{mensagens}</Tela>;

  const empresa = minha.empresa;
  const gestor = minha.eu?.papel === 'Gestor';
  const campo = (rotulo: string, nome: string, resto: Partial<Parameters<typeof Campo>[0]> = {}) => <Campo rotulo={rotulo} valor={dados[nome]} mudar={(v) => setDados((atual) => ({ ...atual, [nome]: v }))} {...resto} />;
  const remover = (texto: string, acao: () => Promise<unknown>, ok: string) => (
    <Pressable role="button" aria-label={texto} onPress={() => agir(acao, ok)}>
      <Text style={estilos.link}>{texto}</Text>
    </Pressable>
  );

  return (
    <Tela estreita>
      <View>
      <Text role="heading" style={estilos.titulo}>
        {empresa.razao_social}
      </Text>
      <Text style={estilos.ajuda}>{`CNPJ ${documento(String(empresa.cnpj))}. Você é ${minha.eu?.papel}${minha.eu?.pode_emitir ? ' e pode emitir' : ''}.`}</Text>
      <Link href="/plano" style={estilos.link}>
        Plano da Empresa
      </Link>
      <Link href="/preparadas" style={estilos.link}>
        Notas preparadas para TAC
      </Link>
      {mensagens}
      {convites}

      {gestor && (
        <>
          <Text style={estilos.secao}>Certificado A1</Text>
          <Text style={estilos.ajuda}>
            {minha.certificado_validade ? `Vale até ${br.data(minha.certificado_validade)}.` : 'Nenhum certificado ativo.'} O novo precisa estar
            no CPF de quem envia, como responsável pelo CNPJ.
          </Text>
          <BotaoLink secundario push href="/documentos?ver=certificado" icone="upload" texto="Enviar certificado novo" />
          <Text style={estilos.secao}>Dados da Empresa</Text>
          <Escolha rotulo="Regime tributário" opcoes={REGIME} valor={dados.regime} mudar={(v) => setDados({ ...dados, regime: v })} />
          {campo('Inscrição estadual', 'inscricao_estadual')}
          <AvisoDaInscricao uf={dados.uf} ie={dados.inscricao_estadual} />
          <RegimeDoSimples dados={dados} mudar={setDados} />
          <Botao
            secundario texto="Salvar regime e inscrição"
            acao={() =>
              agir(() => chamar('rota.nucleo.certificado.salvar_emitente', { regime: dados.regime, inscricao_estadual: dados.inscricao_estadual, ...doSimples(dados) }), 'Dados do emitente salvos.')
            }
          />
          {campo('RNTRC', 'rntrc', { keyboardType: 'number-pad' })}
          {campo('CNPJ da seguradora', 'seguradora_cnpj', {
            formato: 'cnpj',
            mudar: (v) => {
              setDados((atual) => ({ ...atual, seguradora_cnpj: v }));
              nomeDoCnpj(v).then((nome) => nome && setDados((atual) => (atual.seguradora ? atual : { ...atual, seguradora: nome })));
            },
          })}
          {campo('Seguradora', 'seguradora')}
          {campo('Apólice', 'apolice')}
          <Botao
            texto="Salvar dados da Empresa"
            acao={() => agir(() => chamar(`${API}salvar`, { rntrc: dados.rntrc, seguradora: dados.seguradora, seguradora_cnpj: dados.seguradora_cnpj, apolice: dados.apolice }), 'Dados da Empresa salvos.')}
          />
          <LiberacaoDoCNPJ pedirUf />

          <Text style={estilos.secao}>Equipe</Text>
          {minha.equipe?.map((m) => (
            <View key={m.name} style={estilos.linha}>
              <Text style={estilos.rotulo}>{`CPF ${br.documento(String(m.cpf))}, ${m.papel}, ${m.pode_emitir ? 'emite' : 'não emite'} (${m.situacao})`}</Text>
              {m.papel !== 'Gestor' && (
                <>
                  {remover(m.pode_emitir ? `Tirar a emissão de ${br.documento(String(m.cpf))}` : `Deixar ${br.documento(String(m.cpf))} emitir`, () => chamar(`${API}mudar`, { membro: m.name, pode_emitir: m.pode_emitir ? 0 : 1 }), 'Permissão mudou.')}
                  {remover(`Remover ${br.documento(String(m.cpf))} da equipe`, () => chamar(`${API}remover`, { membro: m.name }), 'Pessoa removida. O acesso dela acabou agora.')}
                </>
              )}
            </View>
          ))}
          <Campo rotulo="CPF de quem você convida" formato="cpf" valor={convite.cpf} mudar={(v) => setConvite({ ...convite, cpf: v })} />
          <Campo rotulo="E-mail de quem você convida" valor={convite.email} mudar={(v) => setConvite({ ...convite, email: v })} keyboardType="email-address" />
          <Opcao texto="Operador" marcada={convite.papel === 'Operador'} aoEscolher={() => setConvite({ ...convite, papel: 'Operador' })} />
          <Opcao texto="Gestor" marcada={convite.papel === 'Gestor'} aoEscolher={() => setConvite({ ...convite, papel: 'Gestor' })} />
          <Pressable role="checkbox" aria-checked={emite} aria-label="Pode emitir" onPress={() => setEmite(!emite)} style={[estilos.opcao, emite && estilos.marcada]}>
            <Text style={estilos.rotulo}>Pode emitir</Text>
          </Pressable>
          <Botao secundario texto="Convidar" acao={() => agir(() => chamar(`${API}convidar`, { ...convite, pode_emitir: emite ? 1 : 0 }), 'Convite enviado por e-mail.')} />

          <Text style={estilos.secao}>Aparelhos</Text>
          {minha.aparelhos?.map((a) => (
            <View key={a.name} style={estilos.linha}>
              <Text style={estilos.rotulo}>{`CPF ${br.documento(String(a.cpf))}: ${a.descricao ?? 'aparelho'}, desde ${data(String(a.registrado_em))}`}</Text>
              {remover(`Remover o aparelho de ${br.documento(String(a.cpf))}`, () => chamar(`${API}remover_aparelho`, { nome: a.name }), 'Aparelho removido. Ele só lê agora.')}
            </View>
          ))}
        </>
      )}

      <Text style={estilos.secao}>Veículos</Text>
      {minha.veiculos?.map((v) => (
        <View key={v.name} style={estilos.linha}>
          <Text style={estilos.rotulo}>{`${v.tipo} ${br.placa(String(v.placa))}, tara ${br.peso(v.tara ?? 0)}`}</Text>
          {gestor && remover(`Remover ${br.placa(String(v.placa))}`, () => chamar(`${API}remover_da_frota`, { doctype: 'Veiculo', nome: v.name }), 'Veículo removido.')}
        </View>
      ))}
      {gestor && (
        <>
          <Opcao texto="Tração" marcada={veiculo.tipo === 'Tração'} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Tração' })} />
          <Opcao texto="Reboque" marcada={veiculo.tipo === 'Reboque'} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Reboque' })} />
          <Campo rotulo="Placa" formato="placa" valor={veiculo.placa} mudar={(v) => setVeiculo({ ...veiculo, placa: v })} />
          <Campo rotulo={`Peso do ${veiculo.tipo === 'Reboque' ? 'reboque' : 'caminhão'} vazio (tara), em kg`} formato="numero" valor={veiculo.tara} mudar={(v) => setVeiculo({ ...veiculo, tara: v })} />
          {veiculo.tipo === 'Reboque' && <Campo rotulo="Capacidade (kg)" formato="numero" valor={veiculo.cap_kg} mudar={(v) => setVeiculo({ ...veiculo, cap_kg: v })} />}
          <Campo rotulo="Número de eixos (para o CIOT)" valor={veiculo.eixos} mudar={(v) => setVeiculo({ ...veiculo, eixos: v })} />
          <CampoEstado rotulo="Estado da placa" valor={veiculo.uf} mudar={(uf) => setVeiculo({ ...veiculo, uf })} />
          <TiposDoVeiculo veiculo={veiculo} mudar={setVeiculo} />
          <Botao secundario texto="Salvar veículo" acao={() => agir(() => chamar(`${API}salvar_veiculo`, { ...veiculo, tara: emNumero(veiculo.tara), cap_kg: emNumero(veiculo.cap_kg) || null, eixos: emNumero(veiculo.eixos) || null, proprietario_sou_eu: 1 }), 'Veículo salvo.')} />
        </>
      )}

      <Text style={estilos.secao}>Motoristas</Text>
      <Text style={estilos.ajuda}>O motorista não precisa de conta. Os PDFs da viagem vão para o WhatsApp ou o e-mail dele.</Text>
      {minha.motoristas?.map((m) => (
        <View key={m.name} style={estilos.linha}>
          <Text style={estilos.rotulo}>{`${m.nome}, CPF ${br.documento(String(m.cpf))}`}</Text>
          {gestor && remover(`Remover ${m.nome}`, () => chamar(`${API}remover_da_frota`, { doctype: 'Motorista', nome: m.name }), 'Motorista removido.')}
        </View>
      ))}
      {gestor && (
        <>
          <Campo rotulo="Nome do motorista" valor={motorista.nome} mudar={(v) => setMotorista({ ...motorista, nome: v })} />
          <Campo rotulo="CPF do motorista" formato="cpf" valor={motorista.cpf} mudar={(v) => setMotorista({ ...motorista, cpf: v })} />
          <Campo rotulo="Celular (WhatsApp)" formato="celular" valor={motorista.celular} mudar={(v) => setMotorista({ ...motorista, celular: v })} />
          <Campo rotulo="E-mail do motorista" valor={motorista.email} mudar={(v) => setMotorista({ ...motorista, email: v })} />
          <Botao secundario texto="Salvar motorista" acao={() => agir(() => chamar(`${API}salvar_motorista`, motorista), 'Motorista salvo.')} />
        </>
      )}
      </View>
    </Tela>
  );
}
