// Os dados da Empresa, já preenchidos pelo que o app achou: a pessoa confere, e toca no que quiser mudar.
// O que é do contador fica fechado, à parte, e não entra no caminho de quem só quer emitir.
import { useEffect, useState } from 'react';
import { Text } from 'react-native';

import { chamar } from '../api';
import { AvisoDaInscricao, CAMPOS_SIMPLES, doSimples, EscolhaQueRecolhe, REGIME, RegimeDoSimples, semZero } from '../cadastro';
import { Botao, Campo, estilos } from '../componentes';
import { CampoInscricao, CampoRntrc, Conferir, type Item } from '../confira';
import { doConvite } from '../entidade';
import { CampoDoEndereco, ENDERECO, ENDERECO_CHAVES } from '../endereco';
import * as br from '../formatos';
import { CampoSeguradora } from '../lista-oficial';
import { Aviso, botoes, Placa, Recolhido, Texto } from '../pecas';
import { CampoPix } from '../pix';
import { AindaNaoEmite, lerProntidao, type Prontidao } from '../para-emitir';
import { completar } from '../preencher';
import { API, Parte, Recados, Seguir, useAgir, type Minha } from './comum';

const EMITENTE = ['regime', 'inscricao_estadual', ...ENDERECO_CHAVES, ...CAMPOS_SIMPLES];
const CONTA = ['pix', 'banco', 'agencia'];
const DA_EMPRESA = ['rntrc', ...CONTA, 'seguradora', 'seguradora_cnpj', 'apolice', 'entidade_origem'];

type Conta = { emitente?: Record<string, string | null> | null; inscricoes?: string[]; buscando?: boolean; certificado?: { situacao: string } | null };
const lerConta = (): Promise<Conta | undefined> => chamar('rota.nucleo.certificado.meu_certificado').catch(() => undefined);

/** `achado`: o que a Receita já disse do CNPJ e a Empresa ainda não guardou. Entra preenchido, para conferir e salvar. */
function Campos({ minha, achado, convite, aoSalvar }: { minha: Minha; achado: Record<string, string>; convite?: string; aoSalvar: () => void }) {
  const [salvo] = useState<Record<string, string>>(() => semZero(Object.fromEntries(Object.entries(minha.empresa!).map(([k, v]) => [k, String(v ?? '')]))));
  const [dados, setDados] = useState<Record<string, string>>({ ...salvo, ...achado });
  // A ANTT e a busca da inscrição respondem pelo CNPJ da conta: quem também emite por um CNPJ só seu não mistura os dois.
  const [conta, setConta] = useState<Conta>();
  const [voltas, setVoltas] = useState(0);
  const ler = () => lerConta().then((nova) => {
    if (!nova) return;
    setConta(nova);
    const { cnpj, inscricao_estadual: ie } = nova.emitente ?? {};
    if (ie && cnpj === minha.empresa!.cnpj) setDados((atual) => ({ ...atual, inscricao_estadual: atual.inscricao_estadual || ie }));
  });
  useEffect(() => void ler(), []);
  const daEmpresa = conta?.emitente?.cnpj && conta.emitente.cnpj === minha.empresa!.cnpj ? conta : undefined;
  const [entidades, setEntidades] = useState<string[]>([]);
  const [convidou, setConvidou] = useState<string | null>(null);
  useEffect(() => {
    chamar('rota.nucleo.cadastro.listar_entidades').then(setEntidades, () => undefined);
    doConvite(convite).then(setConvidou, () => undefined);
  }, [convite]);
  // A busca da inscrição corre no servidor: a tela espera uns segundos, e só o campo vazio recebe a resposta.
  const buscando = Boolean(daEmpresa?.buscando && !dados.inscricao_estadual && voltas < 5);
  useEffect(() => {
    if (!buscando) return;
    const espera = setTimeout(() => void ler().then(() => setVoltas((v) => v + 1)), 2000);
    return () => clearTimeout(espera);
  }, [buscando, voltas]);
  const mudar = (c: string) => (v: string) => setDados((atual) => ({ ...atual, [c]: v }));
  const { agir, erro, agindo } = useAgir('dados');
  const mudou = (...campos: string[]) => campos.some((c) => (dados[c] ?? '') !== (salvo[c] ?? ''));
  const item = (id: string, rotulo: string, resto: Partial<Item> = {}, campo: Partial<Parameters<typeof Campo>[0]> = {}): Item => ({
    id, rotulo, texto: dados[id], falta: !salvo[id] && !achado[id], mudou: mudou(id),
    campo: (aoTocar) => <Campo rotulo={rotulo} valor={dados[id]} mudar={mudar(id)} autoFocus={aoTocar} {...campo} />,
    ...resto,
  });
  const regime = <EscolhaQueRecolhe rotulo="Regime tributário" opcoes={REGIME} valor={dados.regime} mudar={mudar('regime')} />;
  const itens: Item[] = [
    // O padrão vem da Receita e fica com o contador; só aparece aqui se ninguém achou.
    ...(salvo.regime ? [] : [item('regime', 'Regime tributário', { texto: REGIME[dados.regime as keyof typeof REGIME], campo: () => regime })]),
    ...ENDERECO.map(([c, rotulo]) => item(c, rotulo, {
      texto: c === 'cep' && dados.cep ? br.cep(dados.cep) : dados[c],
      falta: c !== 'complemento' && !salvo[c] && !achado[c],
      fechaSozinho: c === 'municipio',
      campo: (aoTocar) => <CampoDoEndereco c={c} valor={dados} mudar={setDados} autoFocus={aoTocar} />,
    })),
    item('inscricao_estadual', 'Inscrição estadual', {
      fechaSozinho: true, nota: <AvisoDaInscricao uf={dados.uf} ie={dados.inscricao_estadual} />,
      campo: () => <CampoInscricao valor={dados.inscricao_estadual ?? ''} mudar={mudar('inscricao_estadual')} opcoes={daEmpresa?.inscricoes} buscando={buscando} />,
    }),
    item('rntrc', 'RNTRC', {
      fechaSozinho: true, nota: minha.aviso_rntrc ? <Aviso tom="aviso" texto={minha.aviso_rntrc} /> : null,
      campo: () => <CampoRntrc valor={dados.rntrc ?? ''} mudar={mudar('rntrc')} conferir={daEmpresa?.certificado?.situacao === 'Ativo'} />,
    }),
    item('pix', 'Chave PIX onde recebe o frete', {
      texto: dados.pix ? br.pix(dados.pix) : dados.banco && `Banco ${dados.banco}, agência ${dados.agencia}`,
      falta: !salvo.pix && !salvo.banco, mudou: mudou(...CONTA),
      campo: () => <CampoPix valor={dados} mudar={(c, v) => mudar(c)(v)} prontas={[[String(minha.empresa!.cnpj), 'O CNPJ da Empresa é a chave PIX']]} />,
    }),
    // Vazia, fica fechada: é opcional e não pode parecer um pedido.
    item('seguradora', 'Seguradora', { falta: false, mudou: mudou('seguradora', 'seguradora_cnpj'), fechaSozinho: Boolean(dados.seguradora), campo: () => <CampoSeguradora valor={dados} mudar={(novo) => setDados((atual) => ({ ...atual, ...novo(atual) }))} /> }),
    item('apolice', 'Apólice', { falta: false }), // o seguro pode ser de quem contrata: não segura a primeira Nota
    ...(entidades.length || salvo.entidade_origem ? [item('entidade_origem', 'Entidade que trouxe a sua Empresa', {
      falta: false, fechaSozinho: true,
      campo: () => <EscolhaQueRecolhe rotulo="Entidade que trouxe a sua Empresa (opcional)" opcoes={{ '': 'Sem Entidade', ...Object.fromEntries([...new Set([salvo.entidade_origem, ...entidades])].filter(Boolean).map((x) => [x, x])) }} valor={dados.entidade_origem ?? ''} mudar={mudar('entidade_origem')} />,
      nota: (
        <>
          {convidou && convidou !== dados.entidade_origem ? <Aviso tom="info" texto={`O link que você abriu é de ${convidou}. Para dizer que ela trouxe a sua Empresa, escolha acima e salve.`} /> : null}
          <Texto apoio>A Entidade vê o nome e o CNPJ da Empresa e números arredondados. Nunca vê as suas Cargas nem os seus Fretes.</Texto>
        </>
      ),
    })] : []),
  ];
  const so = (campos: readonly string[]) => Object.fromEntries(campos.map((c) => [c, dados[c]]));
  const salvar = async () => {
    const certo = await agir(async () => {
      if (mudou(...EMITENTE)) await chamar('rota.nucleo.certificado.salvar_emitente', { da_empresa: 1, ...so(['regime', 'inscricao_estadual', ...ENDERECO_CHAVES]), ...doSimples(dados) });
      if (mudou(...DA_EMPRESA)) await chamar(`${API}salvar`, so(DA_EMPRESA));
    }, 'Dados da Empresa salvos.');
    if (certo) aoSalvar();
  };
  const doContador = mudou('regime', ...CAMPOS_SIMPLES);
  return (
    <>
      <Conferir titulo="O que o app já tem" itens={itens} erro={erro} agindo={agindo} salvar={salvar} />
      <Placa>
        <Recolhido titulo="Dados fiscais (para o contador)">
          {salvo.regime ? regime : null}
          <RegimeDoSimples dados={dados} mudar={setDados} />
          {doContador ? <Botao e={botoes} ocupado={agindo} texto="Salvar dados fiscais" acao={salvar} /> : null}
        </Recolhido>
      </Placa>
    </>
  );
}

export function DadosDaEmpresa({ minha, convite }: { minha: Minha; convite?: string }) {
  const [vez, setVez] = useState(0); // salvou: recomeça com o que o servidor guardou, tudo fechado
  const empresa = minha.empresa!;
  const [posso, setPosso] = useState<Prontidao>();
  useEffect(() => void lerProntidao().then(setPosso, () => undefined), [vez]);
  const [achado, setAchado] = useState<Record<string, string> | undefined>(empresa.logradouro ? {} : undefined);
  useEffect(() => {
    if (!achado) completar('cnpj', String(empresa.cnpj), [...ENDERECO_CHAVES, 'regime'], 'cnpj').then((achou) => setAchado(achou?.campos({}) ?? {}), () => setAchado({}));
  }, []);
  return (
    <Parte titulo="Dados da Empresa">
      <Recados em="dados" />
      <Seguir em="dados" />
      <AindaNaoEmite posso={posso} />
      {achado ? <Campos key={vez} minha={minha} achado={vez ? {} : achado} convite={convite} aoSalvar={() => setVez(vez + 1)} />
        : <Text role="status" style={estilos.ajuda}>Buscando os dados da Empresa na Receita...</Text>}
    </Parte>
  );
}
