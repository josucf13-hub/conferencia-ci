// Empresa (#87): cadastro pelo A1, equipe com aparelhos e frota (veículos e motoristas). API em rota/nucleo/empresa.py.
import { Link, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { escolherArquivo } from '../arquivo';
import { doSimples, REGIME, RegimeDoSimples, TiposDoVeiculo } from '../cadastro';
import { Botao, Campo, Escolha, estilos, Opcao, SeisNumeros } from '../componentes';
import { emNumero } from '../dinheiro';
import { doConvite } from '../entidade';
import { LiberacaoDoCNPJ } from '../liberacao';
import { papelDaTela } from '../papel';
import { data, documento, Tela } from '../pecas';
import { CampoPin, type MeuAparelho } from '../pin';
import { EnviarECPF, ProdutorRural } from '../produtor';
import { porque } from '../mensagem';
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
  convites: { name: string; empresa: string; papel: string }[];
  produtor_rural?: boolean; // a chave do Desk (#123)
  aviso?: string | null;
};

export default function Empresa() {
  const [minha, setMinha] = useState<Minha>();
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [pin, setPin] = useState('');
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const [dados, setDados] = useState<Record<string, string>>({});
  const [convite, setConvite] = useState<Record<string, string>>({ papel: 'Operador' });
  const [emite, setEmite] = useState(false);
  const [veiculo, setVeiculo] = useState<Record<string, string>>({ tipo: 'Tração' });
  const [motorista, setMotorista] = useState<Record<string, string>>({});
  const [aviso, setAviso] = useState('');
  const { entidade: codigo } = useLocalSearchParams<{ entidade?: string }>();
  const [entidades, setEntidades] = useState<string[]>([]);
  const [convidou, setConvidou] = useState<string | null>(null);
  const [erro, setErro] = useState('');
  const [comCpf, setComCpf] = useState('');
  const [outra, setOutra] = useState(false);

  async function agir(acao: () => Promise<unknown>, ok = '') {
    setErro('');
    setAviso('');
    try {
      await acao();
      const nova: Minha = await chamar(`${API}minha`);
      setMinha(nova);
      if (nova.empresa) setDados(Object.fromEntries(Object.entries(nova.empresa).map(([k, v]) => [k, String(v ?? '')])));
      setAviso(ok);
    } catch (e) {
      setErro(porque(e));
    }
  }
  useEffect(() => {
    agir(async () => {
      setEntidades(await chamar('rota.nucleo.cadastro.listar_entidades'));
      setConvidou(await doConvite(codigo));
      setAparelho(await chamar('rota.nucleo.aparelho.meu_aparelho'));
    });
  }, []);

  async function escolherPfx() {
    // shortcut: o base64 do seletor só existe na web, como em Documentos.
    const arquivo = await escolherArquivo();
    if (arquivo) setPfx({ nome: arquivo.nome, base64: arquivo.base64.split(',').pop() as string });
  }
  // O A1 prova quem é a Empresa: o CNPJ e a razão social vêm dele, e este aparelho passa a ser o que emite.
  const cadastrar = () =>
    agir(async () => {
      const empresa_nova = papelDaTela() ? 1 : undefined; // com vários papéis (#122), o envio já cadastra a Empresa e entra nela
      const chave_aparelho = await chavePublica(true);
      await chamar('rota.nucleo.certificado.enviar', { pfx_secret: pfx?.base64, password: senha, chave_aparelho, pin_secret: pin || undefined, empresa_nova });
      setPfx(undefined);
      setSenha('');
      setPin('');
      if (!empresa_nova) await chamar(`${API}criar`, {});
      setOutra(false);
    }, 'Empresa cadastrada. Complete o regime e a inscrição estadual.');

  const aceitar = (membro: string) =>
    agir(async () => {
      await chamar(`${API}aceitar`, { membro, chave_aparelho: await chavePublica(true), pin_secret: pin || undefined });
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

  if (minha && (!minha.empresa || outra)) {
    return (
      <Tela estreita>
        <View>
        <Text role="heading" style={estilos.titulo}>
          Empresa
        </Text>
        {mensagens}
        {convites}
        <Text style={estilos.secao}>{outra ? 'Cadastrar outra Empresa' : 'Cadastrar a Empresa'}</Text>
        {minha.produtor_rural && !outra && <Escolha rotulo="Quem contrata" opcoes={{ '': 'Empresa com CNPJ', cpf: 'Produtor rural com CPF' }} valor={comCpf} mudar={setComCpf} />}
        {minha.produtor_rural && !outra && comCpf ? (
          <>
            <Text style={estilos.ajuda}>Envie o seu e-CPF A1. Ele prova quem você é: o CPF e o nome vêm dele. Você contrata Frete, sem equipe, frota nem emissão no app.</Text>
            <EnviarECPF texto="Entrar como produtor rural" pronto={() => agir(async () => undefined)} />
          </>
        ) : (
          <>
            <Text style={estilos.ajuda}>Envie o certificado A1 da Empresa. Ele precisa estar no seu CPF, como responsável.</Text>
            <Botao texto={pfx ? `Arquivo: ${pfx.nome}` : 'Escolher arquivo .pfx'} acao={escolherPfx} />
            <Campo rotulo="Senha do certificado" valor={senha} mudar={setSenha} secreto />
            <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
            <Botao texto="Cadastrar Empresa" acao={cadastrar} />
            {outra && <Botao secundario texto="Voltar" acao={() => setOutra(false)} />}
          </>
        )}
        </View>
      </Tela>
    );
  }
  if (!minha?.empresa) return <Tela estreita>{mensagens}</Tela>;

  const empresa = minha.empresa;
  if (empresa.cpf) return <ProdutorRural nome={String(empresa.razao_social)} cpf={String(empresa.cpf)} aviso={minha.aviso} />;
  const gestor = minha.eu?.papel === 'Gestor';
  const campo = (rotulo: string, nome: string, resto: Partial<Parameters<typeof Campo>[0]> = {}) => <Campo {...resto} rotulo={rotulo} valor={dados[nome]} mudar={(v) => setDados({ ...dados, [nome]: v })} />;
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
      {gestor && (
        <Link href="/contadores" style={estilos.link}>
          Contador da Empresa
        </Link>
      )}
      {!!papelDaTela() && <Botao secundario texto="Cadastrar outra Empresa" acao={() => setOutra(true)} />}
      {mensagens}
      {convites}

      {gestor && (
        <>
          <Text style={estilos.secao}>Dados da Empresa</Text>
          <Escolha rotulo="Regime tributário" opcoes={REGIME} valor={dados.regime} mudar={(v) => setDados({ ...dados, regime: v })} />
          {campo('Inscrição estadual', 'inscricao_estadual')}
          <RegimeDoSimples dados={dados} mudar={setDados} />
          <Botao
            secundario texto="Salvar regime e inscrição"
            acao={() =>
              agir(() => chamar('rota.nucleo.certificado.salvar_emitente', { regime: dados.regime, inscricao_estadual: dados.inscricao_estadual, ...doSimples(dados) }), 'Dados do emitente salvos.')
            }
          />
          {campo('RNTRC', 'rntrc', { keyboardType: 'number-pad' })}
          {campo('Seguradora', 'seguradora')}
          {campo('CNPJ da seguradora', 'seguradora_cnpj', { formato: 'cnpj' })}
          {campo('Apólice', 'apolice')}
          {!!convidou && convidou !== dados.entidade_origem && (
            <Text style={estilos.ajuda}>{`O link que você abriu é de ${convidou}. Para dizer que ela trouxe a sua Empresa, escolha abaixo e salve.`}</Text>
          )}
          <Escolha
            rotulo="Entidade que trouxe a sua Empresa (opcional)"
            opcoes={{ '': 'Sem Entidade', ...Object.fromEntries(entidades.map((e) => [e, e])) }}
            valor={dados.entidade_origem ?? ''}
            mudar={(entidade_origem) => setDados({ ...dados, entidade_origem })}
          />
          <Text style={estilos.ajuda}>A Entidade vê o nome e o CNPJ da Empresa e números arredondados. Nunca vê as suas Cargas nem os seus Fretes.</Text>
          <Botao
            texto="Salvar dados da Empresa"
            acao={() => agir(() => chamar(`${API}salvar`, { rntrc: dados.rntrc, seguradora: dados.seguradora, seguradora_cnpj: dados.seguradora_cnpj, apolice: dados.apolice, entidade_origem: dados.entidade_origem ?? '' }), 'Dados da Empresa salvos.')}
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
              {remover(`Remover o aparelho de ${br.documento(String(a.cpf))}`, () => chamar(`${API}remover_aparelho`, { nome: a.name }), 'Aparelho removido. A pessoa saiu dos apps e do navegador, e só volta a emitir quando registrar um aparelho.')}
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
          {(veiculo.tipo === 'Reboque' || (veiculo.tp_rod && veiculo.tp_rod !== '03')) && <Campo rotulo="Capacidade (kg)" formato="numero" valor={veiculo.cap_kg} mudar={(v) => setVeiculo({ ...veiculo, cap_kg: v })} />}
          <Campo rotulo="Número de eixos (para o CIOT)" valor={veiculo.eixos} mudar={(v) => setVeiculo({ ...veiculo, eixos: v })} />
          <Campo rotulo="UF da placa" valor={veiculo.uf} mudar={(v) => setVeiculo({ ...veiculo, uf: v.toUpperCase() })} />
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
