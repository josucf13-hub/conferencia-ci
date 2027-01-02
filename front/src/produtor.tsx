// Produtor rural com CPF (#123), na tela Empresa: entra com o e-CPF A1, troca o certificado e informa o endereço que vai
// para os documentos de quem leva a carga. Não emite, então não pede o PIN nem registra o aparelho.
import { Link } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { ScrollView, Text } from 'react-native';

import { chamar } from './api';
import { escolherArquivo } from './arquivo';
import { ENDERECO, ENDERECO_CHAVES } from './endereco';
import { CampoCidade } from './cidade';
import { Botao, Campo, Erro, esquerda, estilos, Resumo, useAcao } from './componentes';
import { SO_NOTA } from './servidor';
import { comoDigita } from './nota/campos';
import { ACEITE_DO_A1, CaixaDoCertificado } from './termos';

const API = 'rota.nucleo.certificado.';
const CAMPOS = [['inscricao_estadual', 'Inscrição estadual de produtor rural (se tiver)'], ...ENDERECO] as const;
type Meu = {
  emitente: null | Record<string, string | null>;
  certificado: null | { situacao: string; validade: string; dias_para_vencer: number; renovar: boolean };
};

/** O arquivo do e-CPF e a senha. O servidor confere a ICP-Brasil, a validade e se o CPF é o da conta. */
export function EnviarECPF({ texto, pronto }: { texto: string; pronto: (meu: Meu) => unknown }) {
  const { erro, ocupado, agir } = useAcao();
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [termo, setTermo] = useState(false);
  const escolher = async () => {
    const arquivo = await escolherArquivo();
    if (arquivo) setPfx({ nome: arquivo.nome, base64: arquivo.base64.split(',').pop() as string });
  };
  const enviar = () =>
    agir(async () => {
      if (!termo) throw new Error(ACEITE_DO_A1);
      const meu = await chamar(`${API}enviar`, { pfx_secret: pfx?.base64, password: senha, aceite_do_termo: 1 });
      setPfx(undefined);
      setSenha('');
      await pronto(meu);
    });
  return (
    <>
      <Botao secundario={!!pfx} texto={pfx ? `Arquivo: ${pfx.nome}` : 'Escolher o e-CPF (.pfx)'} acao={escolher} />
      <Campo rotulo="Senha do e-CPF" valor={senha} mudar={setSenha} secreto />
      <CaixaDoCertificado marcado={termo} mudar={setTermo} />
      <Erro texto={erro} />
      <Botao texto={texto} acao={enviar} ocupado={ocupado} />
    </>
  );
}

const cpfInteiro = (cpf: string) => cpf.replace(/(\d{3})(\d{3})(\d{3})(\d{2})/, '$1.$2.$3-$4');

export function ProdutorRural({ nome, cpf, aviso }: { nome: string; cpf: string; aviso?: string | null }) {
  const { erro, ocupado, agir } = useAcao();
  const [certificado, setCertificado] = useState<Meu['certificado']>(null);
  const [dados, setDados] = useState<Record<string, string>>({});
  const [recado, setRecado] = useState('');
  const mostrar = useCallback((meu: Meu) => {
    setCertificado(meu.certificado);
    // O que a pessoa já digitou fica: o cadastro chega depois, e trocar o e-CPF não mexe no endereço.
    setDados((digitado) => ({ ...Object.fromEntries(['inscricao_estadual', ...ENDERECO_CHAVES].map((c) => [c, meu.emitente?.[c] ?? ''])), ...digitado }));
  }, []);
  useEffect(() => {
    agir(async () => mostrar(await chamar(`${API}meu_certificado`)));
  }, [agir, mostrar]);
  const salvar = () =>
    agir(async () => {
      setRecado('');
      const meu = await chamar(`${API}salvar_emitente`, dados);
      setDados((agora) => (agora === dados ? {} : agora)); // sem nada novo digitado, vale o que o servidor guardou
      mostrar(meu);
      setRecado('Dados salvos.');
    });
  const vence = certificado?.situacao === 'Ativo' && certificado.renovar ? ` Vence em ${certificado.dias_para_vencer} dias.` : '';

  return (
    <ScrollView contentContainerStyle={estilos.tela} keyboardShouldPersistTaps="handled">
      <Text role="heading" style={estilos.titulo}>
        {nome}
      </Text>
      <Resumo e={esquerda} rotulo="Seu CPF" valor={cpfInteiro(cpf)} />
      <Text style={estilos.ajuda}>Você contrata Frete como produtor rural, com o CPF. Valem o piso da ANTT, o CIOT, o Vale-Pedágio e o prazo de pagamento, como em toda Empresa.</Text>
      {!!aviso && <Erro texto={aviso} />}
      {!SO_NOTA && (
        <Link href="/frete" style={estilos.link}>
          Abrir o Frete
        </Link>
      )}

      <Text style={estilos.secao}>Endereço nos documentos</Text>
      <Text style={estilos.ajuda}>O seu nome, o CPF e este endereço vão para os documentos fiscais de quem leva a sua carga.</Text>
      {CAMPOS.map(([c, rotulo]) => c === 'municipio' ? (
        <CampoCidade key={c} rotulo={rotulo} valor={dados[c]} uf={dados.uf} mudar={(municipio, uf) => setDados({ ...dados, municipio, uf })} />
      ) : (
        <Campo key={c} rotulo={rotulo} {...comoDigita(c)} valor={dados[c]} mudar={(v) => setDados({ ...dados, [c]: v })} />
      ))}
      <Erro texto={erro} />
      {!!recado && (
        <Text role="status" style={estilos.ajuda}>
          {recado}
        </Text>
      )}
      <Botao texto="Salvar endereço" acao={salvar} ocupado={ocupado} />

      <Text style={estilos.secao}>Seu e-CPF</Text>
      {!!certificado && <Resumo e={esquerda} rotulo={certificado.situacao} valor={`até ${certificado.validade.split('-').reverse().join('/')}.${vence}`} />}
      <Text style={estilos.ajuda}>Para renovar, envie o arquivo novo. Ele toma o lugar do anterior.</Text>
      <EnviarECPF texto="Trocar o e-CPF" pronto={mostrar} />
      {certificado?.situacao === 'Ativo' && (
        <Botao secundario texto="Remover o e-CPF" acao={() => agir(async () => mostrar(await chamar(`${API}remover`, { confirmar: 1 })))} ocupado={ocupado} />
      )}
    </ScrollView>
  );
}
