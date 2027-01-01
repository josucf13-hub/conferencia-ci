// Os dados da Empresa, já preenchidos pelo que o app achou: a pessoa confere, e toca no que quiser mudar.
// O que é do contador fica fechado, à parte, e não entra no caminho de quem só quer emitir.
import { useEffect, useState } from 'react';

import { chamar } from '../api';
import { AvisoDaInscricao, CAMPOS_SIMPLES, doSimples, EscolhaQueRecolhe, REGIME, RegimeDoSimples, semZero } from '../cadastro';
import { Botao, Campo } from '../componentes';
import { CampoInscricao, CampoRntrc, Conferir, type Item } from '../confira';
import { CampoDoEndereco, ENDERECO, ENDERECO_CHAVES } from '../endereco';
import * as br from '../formatos';
import { CampoSeguradora } from '../lista-oficial';
import { Aviso, botoes, Placa, Recolhido } from '../pecas';
import { API, Parte, Recados, useAgir, type Minha } from './comum';

const EMITENTE = ['regime', 'inscricao_estadual', ...ENDERECO_CHAVES, ...CAMPOS_SIMPLES];
const SEGURO = ['rntrc', 'seguradora', 'seguradora_cnpj', 'apolice'];

function Campos({ minha, aoSalvar }: { minha: Minha; aoSalvar: () => void }) {
  const [salvo] = useState<Record<string, string>>(() => semZero(Object.fromEntries(Object.entries(minha.empresa!).map(([k, v]) => [k, String(v ?? '')]))));
  const [dados, setDados] = useState(salvo);
  // A ANTT e a busca da inscrição respondem pelo CNPJ da conta: quem também emite por um CNPJ só seu não mistura os dois.
  const [conta, setConta] = useState<{ emitente?: { cnpj?: string } | null; inscricoes?: string[]; certificado?: { situacao: string } | null }>();
  useEffect(() => void chamar('rota.nucleo.certificado.meu_certificado').then(setConta, () => undefined), []);
  const daEmpresa = conta?.emitente?.cnpj && conta.emitente.cnpj === minha.empresa!.cnpj ? conta : undefined;
  const mudar = (c: string) => (v: string) => setDados((atual) => ({ ...atual, [c]: v }));
  const { agir, erro, agindo } = useAgir('dados');
  const mudou = (...campos: string[]) => campos.some((c) => (dados[c] ?? '') !== (salvo[c] ?? ''));
  const item = (id: string, rotulo: string, resto: Partial<Item> = {}, campo: Partial<Parameters<typeof Campo>[0]> = {}): Item => ({
    id, rotulo, texto: dados[id], falta: !salvo[id], mudou: mudou(id),
    campo: (aoTocar) => <Campo rotulo={rotulo} valor={dados[id]} mudar={mudar(id)} autoFocus={aoTocar} {...campo} />,
    ...resto,
  });
  const regime = <EscolhaQueRecolhe rotulo="Regime tributário" opcoes={REGIME} valor={dados.regime} mudar={mudar('regime')} />;
  const itens: Item[] = [
    // O padrão vem da Receita e fica com o contador; só aparece aqui se ninguém achou.
    ...(salvo.regime ? [] : [item('regime', 'Regime tributário', { campo: () => regime })]),
    ...ENDERECO.map(([c, rotulo]) => item(c, rotulo, {
      texto: c === 'cep' && dados.cep ? br.cep(dados.cep) : dados[c],
      falta: c !== 'complemento' && !salvo[c],
      fechaSozinho: c === 'municipio',
      campo: (aoTocar) => <CampoDoEndereco c={c} valor={dados} mudar={setDados} autoFocus={aoTocar} />,
    })),
    item('inscricao_estadual', 'Inscrição estadual', {
      fechaSozinho: true, nota: <AvisoDaInscricao uf={dados.uf} ie={dados.inscricao_estadual} />,
      campo: () => <CampoInscricao valor={dados.inscricao_estadual ?? ''} mudar={mudar('inscricao_estadual')} opcoes={daEmpresa?.inscricoes} buscando={false} />,
    }),
    item('rntrc', 'RNTRC', {
      fechaSozinho: true, nota: minha.aviso_rntrc ? <Aviso tom="aviso" texto={minha.aviso_rntrc} /> : null,
      campo: () => <CampoRntrc valor={dados.rntrc ?? ''} mudar={mudar('rntrc')} conferir={daEmpresa?.certificado?.situacao === 'Ativo'} />,
    }),
    item('seguradora', 'Seguradora', { mudou: mudou('seguradora', 'seguradora_cnpj'), fechaSozinho: true, campo: () => <CampoSeguradora valor={dados} mudar={(novo) => setDados((atual) => ({ ...atual, ...novo(atual) }))} /> }),
    item('apolice', 'Apólice'),
  ];
  const so = (campos: readonly string[]) => Object.fromEntries(campos.map((c) => [c, dados[c]]));
  const salvar = async () => {
    const certo = await agir(async () => {
      if (mudou(...EMITENTE)) await chamar('rota.nucleo.certificado.salvar_emitente', { da_empresa: 1, ...so(['regime', 'inscricao_estadual', ...ENDERECO_CHAVES]), ...doSimples(dados) });
      if (mudou(...SEGURO)) await chamar(`${API}salvar`, so(SEGURO));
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

export function DadosDaEmpresa({ minha }: { minha: Minha }) {
  const [vez, setVez] = useState(0); // salvou: recomeça com o que o servidor guardou, tudo fechado
  return (
    <Parte titulo="Dados da Empresa">
      <Recados em="dados" />
      <Campos key={vez} minha={minha} aoSalvar={() => setVez(vez + 1)} />
    </Parte>
  );
}
