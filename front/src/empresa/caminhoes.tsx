// Os caminhões e reboques da frota: a lista, a ficha e a tela de adicionar.
import { useState } from 'react';

import { chamar } from '../api';
import { EscolhaQueRecolhe, TiposDoVeiculo, TP_CAR, TP_ROD, levaCarga } from '../cadastro';
import { CampoEstado } from '../cidade';
import { ComPergunta } from '../com-pergunta';
import { Botao, Campo, Opcao } from '../componentes';
import { Conferir, FotoDoCaminhao, type Item } from '../confira';
import { emNumero, noCampo } from '../dinheiro';
import * as br from '../formatos';
import { Aviso, botoes, Dados, Placa, Titulo, useLargo } from '../pecas';
import { estado } from '../ufs';
import { API, campoDoErro, Ficha, ListaComFicha, Recados, useAgir, useVoltar, type Linha, type Minha } from './comum';

const VER = 'caminhoes';
const CAMPOS = { uf: /UF da placa/, placa: /^Placa|^A placa/, tara: /tara/, cap_kg: /capacidade/, eixos: /eixos/ };
const TARA = 'Está escrito no próprio veículo, com a palavra TARA.';
const cru = (v: unknown) => String(v ?? '').replace(/\W/g, '').toUpperCase();
const oNovo = (placa: string) => (m: Minha) => m.veiculos?.find((v) => cru(v.placa) === cru(placa))?.name;
const tipoDe = (v: Linha) => (v.tipo === 'Reboque' ? 'Reboque' : (TP_ROD[v.tp_rod as keyof typeof TP_ROD] ?? 'Caminhão'));

/** A foto do documento preenche; digitar é a segunda opção. */
function Adicionar() {
  const [lido, setLido] = useState<{ v: Linha; aviso?: string }>();
  const [aMao, setAMao] = useState(false);
  if (aMao) return <AMao />;
  if (!lido) return <Ficha titulo="Adicionar caminhão"><FotoDoCaminhao aoLer={(v, aviso) => setLido({ v: { ...(v as Omit<Linha, 'name'>), name: '', tipo: v.tipo || 'Tração' }, aviso })} aMao={() => setAMao(true)} /></Ficha>;
  return (
    <>
      <Titulo>Adicionar caminhão</Titulo>
      <Aviso tom="info" texto={lido.aviso ?? 'Documento lido. Confira e diga só o que falta.'} />
      <DadosDoCaminhao v={lido.v} titulo="O que o app leu" />
    </>
  );
}

function AMao() {
  const [veiculo, setVeiculo] = useState<Record<string, string>>({ tipo: 'Tração' });
  const { agir, erro, agindo } = useAgir(VER);
  const voltar = useVoltar();
  const reboque = veiculo.tipo === 'Reboque';
  const onde = campoDoErro(erro, CAMPOS);
  const campo = (rotulo: string, nome: keyof typeof CAMPOS, formato?: 'placa' | 'numero') => (
    <Campo rotulo={rotulo} formato={formato} valor={veiculo[nome]} mudar={(v) => setVeiculo((antes) => ({ ...antes, [nome]: v }))} erro={onde === nome ? erro : undefined} />
  );
  const salvar = async () => {
    const corpo = { ...veiculo, tara: emNumero(veiculo.tara), cap_kg: emNumero(veiculo.cap_kg) || null, eixos: emNumero(veiculo.eixos) || null, proprietario_sou_eu: 1 };
    if (await agir(() => chamar(`${API}salvar_veiculo`, corpo), reboque ? 'Reboque salvo.' : 'Caminhão salvo.', { novo: oNovo(veiculo.placa) })) voltar(VER);
  };
  return (
    <Ficha titulo="Adicionar caminhão">
      <Opcao texto="Caminhão" marcada={!reboque} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Tração' })} />
      <Opcao texto="Reboque" marcada={reboque} aoEscolher={() => setVeiculo({ ...veiculo, tipo: 'Reboque' })} />
      {campo('Placa', 'placa', 'placa')}
      <CampoEstado rotulo="Estado da placa" valor={veiculo.uf} mudar={(uf) => setVeiculo({ ...veiculo, uf })} erro={onde === 'uf' ? erro : undefined} />
      {campo(`Peso do ${reboque ? 'reboque' : 'caminhão'} vazio (tara), em kg`, 'tara', 'numero')}
      {campo('Número de eixos', 'eixos', 'numero')}
      <TiposDoVeiculo veiculo={veiculo} mudar={setVeiculo} />
      {levaCarga(veiculo) ? campo('Capacidade (kg)', 'cap_kg', 'numero') : null}
      {onde ? null : <Aviso texto={erro} />}
      <Botao e={botoes} ocupado={agindo} texto={reboque ? 'Salvar reboque' : 'Salvar caminhão'} acao={salvar} />
    </Ficha>
  );
}

/** Os dados do veículo: o que falta primeiro, e tocar no valor edita ali mesmo. Sem `name`, é o que a foto acabou de ler. */
function DadosDoCaminhao({ v, titulo }: { v: Linha; titulo?: string }) {
  const [salvo] = useState<Record<string, string>>(() => ({ tipo: String(v.tipo), ...Object.fromEntries(['placa', 'uf', 'tp_rod', 'tp_car'].map((c) => [c, String(v[c] ?? '')])), ...Object.fromEntries(['tara', 'cap_kg', 'eixos'].map((c) => [c, Number(v[c]) ? noCampo(v[c]) : ''])) }));
  const [valor, setValor] = useState(salvo);
  const { agir, erro, agindo } = useAgir(v.name ? `${VER}/${v.name}` : VER);
  const voltar = useVoltar();
  const reboque = valor.tipo === 'Reboque';
  const onde = campoDoErro(erro, CAMPOS);
  const mudou = (c: string) => valor[c] !== salvo[c];
  const item = (id: keyof typeof CAMPOS, rotulo: string, texto: string, formato?: 'placa' | 'numero', ajuda?: string): Item => ({
    id, rotulo, texto, falta: !salvo[id], mudou: mudou(id),
    campo: (aoTocar) => <Campo rotulo={rotulo} formato={formato} ajuda={ajuda} valor={valor[id]} mudar={(x) => setValor((antes) => ({ ...antes, [id]: x }))} erro={onde === id ? erro : undefined} autoFocus={aoTocar} />,
  });
  const salvar = async () => {
    const quem = v.name ? { nome: v.name } : { proprietario_sou_eu: 1 };
    const certo = await agir(
      () => chamar(`${API}salvar_veiculo`, { ...quem, ...valor, tara: emNumero(valor.tara), cap_kg: emNumero(valor.cap_kg) || null, eixos: emNumero(valor.eixos) || null }),
      reboque ? 'Reboque salvo.' : 'Caminhão salvo.', v.name ? {} : { novo: oNovo(valor.placa) },
    );
    if (certo && !v.name) voltar(VER);
  };
  return (
    <Conferir
      titulo={titulo} erro={erro} erroEm={onde} agindo={agindo} salvar={salvar} texto={reboque ? 'Salvar reboque' : 'Salvar caminhão'}
      itens={[
        item('placa', 'Placa', br.placa(valor.placa), 'placa'),
        { ...item('uf', 'Estado da placa', ''), fechaSozinho: true, campo: () => <CampoEstado rotulo="Estado da placa" valor={valor.uf} mudar={(uf) => setValor((antes) => ({ ...antes, uf }))} erro={onde === 'uf' ? erro : undefined} /> },
        item('tara', 'Peso vazio (tara), em kg', valor.tara && br.peso(emNumero(valor.tara)), 'numero', TARA),
        ...(levaCarga(valor) ? [item('cap_kg', 'Capacidade (kg)', valor.cap_kg && br.peso(emNumero(valor.cap_kg)), 'numero')] : []),
        item('eixos', 'Número de eixos', valor.eixos, 'numero'),
        ...(v.name ? [] : [{ id: 'tipo', rotulo: 'É caminhão ou reboque', mudou: mudou('tipo'), fechaSozinho: true, campo: () => <EscolhaQueRecolhe rotulo="É caminhão ou reboque" opcoes={{ Tração: 'Caminhão', Reboque: 'Reboque' }} valor={valor.tipo} mudar={(tipo) => setValor((antes) => ({ ...antes, tipo }))} /> }]),
        { id: 'tipos', rotulo: 'Tipo', falta: !salvo.tp_car || (!reboque && !salvo.tp_rod), mudou: mudou('tp_rod') || mudou('tp_car'), fechaSozinho: true, campo: () => <TiposDoVeiculo veiculo={valor} mudar={setValor} /> },
      ]}
    />
  );
}

function FichaDoCaminhao({ v, gestor }: { v: Linha; gestor: boolean }) {
  const placa = br.placa(String(v.placa));
  const largo = useLargo();
  const { agir, erro } = useAgir(VER);
  const voltar = useVoltar();
  const linhas: [string, string | false | null][] = [
    ['Tipo', tipoDe(v)],
    ['Carroceria', TP_CAR[v.tp_car as keyof typeof TP_CAR] ?? null],
    ['Peso vazio (tara)', br.peso(v.tara ?? 0)],
    ['Capacidade', Boolean(v.cap_kg) && br.peso(v.cap_kg!)],
    ['Eixos', Boolean(v.eixos) && String(v.eixos)],
    ['Estado da placa', Boolean(v.uf) && estado(String(v.uf))],
  ];
  return (
    <>
      {gestor ? (
        <>
          {largo ? null : <Titulo>{placa}</Titulo>}
          <Recados em={`${VER}/${v.name}`} />
          <DadosDoCaminhao key={JSON.stringify(v)} v={v} titulo={largo ? placa : undefined} />
        </>
      ) : (
        <Ficha titulo={placa}>
          <Dados linhas={linhas.filter((l): l is [string, string] => Boolean(l[1]))} />
        </Ficha>
      )}
      {gestor ? (
        <Placa>
          <ComPergunta botao
            nome={`Remover ${placa}`}
            texto={v.tipo === 'Reboque' ? 'Remover reboque' : 'Remover caminhão'}
            depois="O veículo sai da frota."
            acao={async () => void ((await agir(() => chamar(`${API}remover_da_frota`, { doctype: 'Veiculo', nome: v.name }), 'Veículo removido.')) && voltar(VER))}
          />
          <Aviso texto={erro} />
        </Placa>
      ) : null}
    </>
  );
}

export function Caminhoes({ minha, gestor, qual }: { minha: Minha; gestor: boolean; qual?: string }) {
  return (
    <ListaComFicha
      ver={VER}
      qual={qual}
      titulo="Caminhões"
      ajuda="Toque em um caminhão para abrir a ficha. Os reboques ficam na mesma lista."
      vazio="Com o caminhão cadastrado, você o escolhe na Nota, sem digitar a placa e o peso de novo."
      procurar="Procurar pela placa"
      adicionar={gestor ? { texto: 'Adicionar caminhão', tela: <Adicionar key="novo" /> } : undefined}
      itens={(minha.veiculos ?? []).map((v) => ({
        id: v.name,
        titulo: br.placa(String(v.placa)),
        sub: `${tipoDe(v)}, tara ${br.peso(v.tara ?? 0)}`,
        procura: String(v.placa),
        ficha: <FichaDoCaminhao key={v.name} v={v} gestor={gestor} />,
      }))}
    />
  );
}
