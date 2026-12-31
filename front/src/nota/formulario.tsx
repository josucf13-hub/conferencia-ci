// O formulário da Nota (#55): os campos que a pessoa digita ou que a leitura da DANFE sugere (#56), o corpo que
// vai ao salvar e as placas da edição, de TAC contratado até Vale-pedágio.
import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { naFila } from '../api';
import { Botao, Campo, Escolha, Opcao, Resumo } from '../componentes';
import type { Foto } from '../arquivo';
import { escolherELerPdf, fotografarELer, type Conferencia, type Leitura } from '../danfe';
import type { Pagina } from '../leitor-danfe';
import { guardar, remover } from '../rascunho-guardado';
import { emNumero, noCampo } from '../dinheiro';
import {
  APOLICE, AVISO_SEGURO, CARGA, CATEGORIA, FORMULARIO, lerParcelas, limpar, NUMEROS, PERCURSO, SEGURO, TAC, TIPO_CARGA,
  TOMADOR, VALE_PEDAGIO,
} from './campos';
import type { Rascunho } from '../rascunho-guardado';
import { useSemSinal } from '../sinal';
import { CiotEPagamento } from './ciot';
import { API, CamposDaParte, Faixa, LerCodigo, Linhas, Placa, useEstilos, type Agir, type Nota, type Parte } from './comum';
import { comDanfe, daNota, type Entrega, linhasDe, NOVA, OutrasEntregas, ondeMarcar, outro, somada } from './entregas';
import { type EntregaDoFrete, entregasDoCorpo, EntregasDoFrete, lerEntregas, partesDasEntregas } from './entregas-do-frete';
import { NaoLidos } from './nao-lidos';
import { Caminhao, type Frota } from './frota';
import { ContratadoPorTransportadora, DoRepasse } from './subcontratacao';

const NAS_ENTREGAS = ['valor_carga', 'peso', 'cep_carga', 'cep_descarga']; // cada entrega diz os seus (#115)
export const NAO_LIDO = 'Não deu para ler este dado com segurança. Preencha.';
const NA_CIDADE = 'Frete dentro da cidade: sai a NFS-e pelo Emissor Nacional, sem CT-e nem MDF-e.';

export function useFormulario() {
  const [campos, setCampos] = useState<Record<string, string>>({ toma: '0', tipo_carga: '05', seguro_responsavel: '1' });
  const [remetente, setRemetente] = useState<Parte>({});
  const [destinatario, setDestinatario] = useState<Parte>({});
  const [tomador, setTomador] = useState<Parte>({}); // a transportadora que contratou (#86)
  // Só um trecho: de quem ele pega e a quem entrega, quando não é o remetente nem o destinatário.
  const [expedidor, setExpedidor] = useState<Parte>();
  const [recebedor, setRecebedor] = useState<Parte>();
  const [chaves, setChaves] = useState('');
  const [parcelas, setParcelas] = useState(''); // o frete a prazo, uma parcela por linha (#55)
  const [camera, setCamera] = useState(false);
  const [leitura, setLeitura] = useState(''); // o que a leitura da DANFE achou e sugere; a pessoa confere
  const [foto, setFoto] = useState<string>(); // a foto da DANFE que o OCR leu; o salvar a apaga (#69)
  const [travados, setTravados] = useState<string[]>([]); // o que veio do Frete fechado e não muda aqui (#101)
  const [doFrete, setDoFrete] = useState<EntregaDoFrete[]>([]); // só na Nota de um Frete com várias coletas ou entregas (#115)
  const [linhas, setLinhas] = useState<Pagina[]>(); // a foto lida sem sinal, antes de a Nota existir no servidor (#99)
  const [guardada, setGuardada] = useState<string>(); // o rascunho cifrado com as linhas da foto desta Nota (#99)
  const [fotoLocal, setFotoLocal] = useState<Foto>(); // a foto lida no celular: só sobe se a pessoa mandar (#99)
  const [naoLidos, setNaoLidos] = useState<string[]>([]); // o que a leitura da foto deixou vazio por falta de segurança (#99)
  const [erros, setErros] = useState<Record<string, string>>({}); // o que falta ou foi recusado, no campo certo, até a pessoa mexer nele
  const [entregas, setEntregas] = useState<Entrega[]>([]); // as outras entregas; a primeira são os campos acima (#57)
  const [ajuste, setAjuste] = useState<Record<string, string>>({}); // o frete da primeira entrega, quando a pessoa muda a divisão
  const [cidade, setCidade] = useState(''); // origem e destino na mesma cidade: o aviso da NFS-e (#66)

  // Mesma cidade na origem e no destino: antes de preencher o resto, o servidor diz se a NFS-e sai (#66).
  const lugar = (ponta: string) => `${(campos[`${ponta}_municipio`] ?? '').trim().toLowerCase()}|${(campos[`${ponta}_uf`] ?? '').trim().toUpperCase()}`;
  const naCidade = lugar('origem').length > 4 && lugar('origem') === lugar('destino') ? lugar('origem') : '';
  useEffect(() => {
    if (!naCidade) return setCidade('');
    const q = new URLSearchParams({ municipio: campos.origem_municipio ?? '', uf: campos.origem_uf ?? '' });
    naFila(`${API}.conferir_cidade?${q}`).then((r) => setCidade(r.aviso ?? NA_CIDADE), () => setCidade(NA_CIDADE));
  }, [naCidade]);

  // Leitura da DANFE (#56): a chave entra na lista e os campos lidos ficam no formulário para a pessoa conferir.
  // `soVazios`: a leitura que chega depois (sem sinal, ou a que o servidor faz da foto) só sugere; o que a pessoa já digitou fica.
  function preencher(lida: Partial<Leitura> & { chave: string; conferencia: Conferencia }, soVazios = false) {
    setCamera(false);
    setFotoLocal(lida.fotoLocal);
    const faltam = lida.nao_lidos ?? [];
    setNaoLidos(faltam);
    setErros((atuais) => ({ ...atuais, ...Object.fromEntries(faltam.map((c) => [c === 'chave' ? 'nfes' : c, NAO_LIDO])) }));
    if (lida.foto) setFoto(lida.foto);
    const daPrimeira = chaves.split(/\s+/).filter(Boolean);
    // Outro remetente ou destinatário é outra entrega, e não uma correção da primeira.
    if (daPrimeira.length && !daPrimeira.includes(lida.chave) && (outro(remetente, lida.remetente) || outro(destinatario, lida.destinatario))) {
      const achada = entregas.findIndex((x) => !outro(x.destinatario, lida.destinatario) && !outro(x.mesmaColeta ? remetente : x.remetente, lida.remetente));
      const i = achada < 0 ? entregas.length : achada;
      setEntregas((todas) => (i < todas.length ? todas.map((x, j) => (j === i ? comDanfe(x, lida, remetente) : x)) : [...todas, comDanfe(NOVA, lida, remetente)]));
      setLeitura([lida.conferencia.aviso, `Esta DANFE é de outra entrega: os dados foram para a entrega ${i + 2}.`, 'Confira os campos antes de continuar.'].filter(Boolean).join(' '));
      return;
    }
    setChaves((atual) => (atual.split(/\s+/).includes(lida.chave) ? atual : [atual.trim(), lida.chave].filter(Boolean).join('\n')));
    const cheios = (p: object = {}) => Object.fromEntries(Object.entries(p).filter(([, v]) => v != null && v !== '').map(([k, v]) => [k, String(v)]));
    const mesclar = <T extends object>(atual: T, novo: Record<string, string>): T => (soVazios ? { ...novo, ...cheios(atual) } : { ...atual, ...novo }) as T;
    setRemetente((r) => mesclar(r, cheios(lida.remetente)));
    setDestinatario((d) => mesclar(d, cheios(lida.destinatario)));
    const toma = lida.sugestao?.toma;
    if (lida.sugestao?.subcontratacao) setTomador((t) => mesclar(t, cheios(lida.sugestao?.tomador)));
    const r = lida.remetente ?? {}, d = lida.destinatario ?? {};
    setCampos((c) => {
      const cheiosDe = Object.fromEntries(Object.entries(c).filter(([, v]) => v != null && v !== ''));
      const enderecos = cheios({ origem_municipio: r.municipio, origem_uf: r.uf, destino_municipio: d.municipio, destino_uf: d.uf, cep_carga: r.cep, cep_descarga: d.cep });
      const daCarga = {
        ...cheios({ produto: lida.produto, ncm: lida.ncm }), ...somada(c, lida, daPrimeira),
        ...(toma === '0' || toma === '3' ? { toma } : {}),
        ...(lida.sugestao?.subcontratacao ? { subcontratacao: '1' } : {}),
      };
      // O endereço da DANFE cede ao que a pessoa digitou, e o resto da leitura vale. Só vazios: tudo cede.
      return soVazios ? { ...enderecos, ...daCarga, ...cheiosDe } : { ...enderecos, ...cheiosDe, ...daCarga };
    });
    const somou = daPrimeira.length > 0 && !daPrimeira.includes(lida.chave) && 'O peso e o valor desta NF-e foram somados aos que já estavam na tela.';
    setLeitura([lida.conferencia.aviso, lida.sugestao?.motivo, somou, 'Confira os campos antes de continuar.'].filter(Boolean).join(' '));
  }

  // Sem sinal (#99): as linhas da foto ficam neste aparelho até a pessoa confirmar ou descartar. Com a Nota já no
  // servidor vão para o rascunho cifrado dela; sem Nota, seguem junto do rascunho dela (salvar.ts).
  async function guardarLinhas(paginas: Pagina[], nota?: string) {
    if (nota) {
      await guardar(`danfe-${nota}`, { sugerir_para: nota, linhas_danfe: paginas });
      setGuardada(`danfe-${nota}`);
    } else setLinhas(paginas);
  }

  // Ao confirmar ou descartar a leitura, as linhas saem do aparelho.
  async function soltarLinhas() {
    setLinhas(undefined);
    if (guardada) await remover(guardada);
    setGuardada(undefined);
  }

  const corrigido = (campo: string) => setErros(({ [campo]: _, ...resto }) => resto);

  // Marca no formulário o que o servidor apontou. A falta que cobre vários campos (nome, rua, cidade) fica curta em cada um.
  function marcar(lida?: Nota) {
    const lista = lida?.campos_com_erro ?? [];
    const varios = (texto: string) => lista.filter((x) => x.texto === texto).length > 1;
    setErros(Object.fromEntries(lista.map(({ campo, texto }) => [ondeMarcar(campo, entregas), varios(texto) ? 'Falta este dado.' : lida!.pendencias.includes(texto) ? `Falta ${texto}.` : texto])));
  }

  // A Nota que o servidor devolve volta ao formulário.
  function aplicar(lida: Nota) {
    // O número que o servidor guarda como 0 volta vazio: o salvar manda 0 do mesmo jeito, e a tela não mostra "zero" no lugar do que falta.
    setCampos(Object.fromEntries(FORMULARIO.filter((k) => lida[k] != null && !(NUMEROS.has(k) && lida[k] === 0)).map((k) => [k, NUMEROS.has(k) ? noCampo(lida[k]) : String(lida[k])])));
    // Sem a linha no servidor (ainda sem documento), fica o que a pessoa digitou.
    setRemetente((atual) => lida.participantes.find((x) => x.papel === 'Remetente') ?? atual);
    setDestinatario((atual) => lida.participantes.find((x) => x.papel === 'Destinatário') ?? atual);
    setTomador((atual) => lida.participantes.find((x) => x.papel === 'Tomador') ?? atual);
    setExpedidor((atual) => lida.participantes.find((x) => x.papel === 'Expedidor') ?? atual);
    setRecebedor((atual) => lida.participantes.find((x) => x.papel === 'Recebedor') ?? atual);
    setChaves(lida.nfes.map((n) => n.chave).join('\n'));
    setTravados(lida.travados ?? []);
    setDoFrete((atuais) => lerEntregas(lida, atuais));
    setParcelas((lida.parcelas ?? []).map((p) => `${p.vencimento} ${noCampo(p.valor)}`).join('\n'));
    // Com várias entregas, a Nota resume a viagem nos campos dela; o formulário mostra a primeira e, embaixo, as outras.
    const varias = lida.travados?.includes('entregas') ? undefined : daNota(lida, entregas);
    setEntregas(varias?.outras ?? []);
    setAjuste(varias?.ajuste ?? {});
    if (!varias) return;
    setCampos((c) => ({ ...c, ...varias.campos }));
    setChaves(varias.chaves);
    if (varias.remetente) setRemetente(varias.remetente);
    if (varias.destinatario) setDestinatario(varias.destinatario);
  }

  const subcontratado = campos.subcontratacao === '1';
  const soUmTrecho = subcontratado && campos.trecho === '1';

  // O que a tela tem, para o rascunho guardado neste aparelho voltar inteiro.
  const estado = { campos, remetente, destinatario, tomador, expedidor, recebedor, chaves, parcelas, foto, linhas, entregas, ajuste };
  function reabrir({ corpo: guardado, formulario }: Rascunho) {
    if (!formulario) return aplicar({ nfes: [], participantes: [], ...guardado } as unknown as Nota);
    const de = formulario as typeof estado;
    setCampos(de.campos);
    setRemetente(de.remetente);
    setDestinatario(de.destinatario);
    setTomador(de.tomador);
    setExpedidor(de.expedidor);
    setRecebedor(de.recebedor);
    setChaves(de.chaves);
    setParcelas(de.parcelas);
    setFoto(de.foto);
    setLinhas(de.linhas);
    setEntregas(de.entregas ?? []); // o rascunho de antes desta versão não tem
    setAjuste(de.ajuste ?? {});
  }

  const mudarEntrega = (i: number, muda: (x: Entrega) => Entrega, campo?: string) => {
    if (campo) corrigido(`entregas.${i + 2}.${campo}`);
    setEntregas((todas) => todas.map((x, j) => (j === i ? muda(x) : x)));
  };

  // O corpo do salvar; extra vai só na Nota nova (os reboques da frota).
  const corpo = (nota: Nota | undefined, extra: Record<string, unknown>) => ({ ...Object.fromEntries(Object.entries({
    ...Object.fromEntries(Object.entries(campos).map(([k, v]) => [k, NUMEROS.has(k) ? emNumero(v) : v])),
    ...(nota ? { nota: nota.name } : {}),
    // Sem documento a linha não vai: o servidor a exige, e a falta aparece nas pendências em linguagem simples.
    participantes: [
      ...(doFrete.length ? partesDasEntregas(doFrete) : [{ ...limpar(remetente), papel: 'Remetente' }, { ...limpar(destinatario), papel: 'Destinatário' }]),
      ...(subcontratado || campos.toma === '4' ? [{ ...limpar(tomador), papel: 'Tomador' }] : []),
      ...(soUmTrecho && expedidor ? [{ ...limpar(expedidor), papel: 'Expedidor' }] : []),
      ...(soUmTrecho && recebedor ? [{ ...limpar(recebedor), papel: 'Recebedor' }] : []),
      ...entregas.flatMap((x) => [
        ...(x.mesmaColeta ? [] : [{ ...limpar(x.remetente), papel: 'Remetente' }]),
        { ...limpar(x.destinatario), papel: 'Destinatário' },
      ]),
    ].filter((p: Parte, i, todas) => p.documento && todas.findIndex((o: Parte) => o.papel === p.papel && o.documento === p.documento && (!doFrete.length || o.ie === p.ie)) === i),
    // Com uma entrega só, o servidor não quer linha: a lista vazia vai apenas para tirar as que a pessoa apagou.
    ...(entregas.length || (nota?.entregas?.length ?? 0) > 1 ? { entregas: linhasDe({ campos, remetente, destinatario, chaves, ajuste }, entregas) } : {}),
    nfes: chaves.split(/\s+/).filter(Boolean).map((chave) => ({ chave })),
    parcelas: campos.pagamento_a_prazo === '1' ? lerParcelas(parcelas) : [],
    ...(nota ? {} : extra),
    ...(foto ? { foto } : {}),
  }).filter(([k]) => !travados.includes(k) && !(doFrete.length && k === 'nfes'))), ...(doFrete.length ? { entregas: entregasDoCorpo(doFrete) } : {}) });

  return {
    campos, setCampos, remetente, setRemetente, destinatario, setDestinatario, tomador, setTomador, chaves, setChaves,
    expedidor, setExpedidor, recebedor, setRecebedor, soUmTrecho,
    parcelas, setParcelas, camera, setCamera, leitura, setLeitura, setFoto, cidade, subcontratado, travados, doFrete, setDoFrete,
    entregas, setEntregas, mudarEntrega, ajuste, setAjuste,
    erros, corrigido, marcar,
    mudar: (campo: string) => (v: string) => (corrigido(campo), setCampos((c) => ({ ...c, [campo]: v }))), // funcional: duas mudanças seguidas não se desfazem
    preencher, aplicar, corpo, estado, reabrir,
    linhas, setLinhas, guardada, setGuardada, guardarLinhas, soltarLinhas, fotoLocal, setFotoLocal, naoLidos,
  };
}
export type Formulario = ReturnType<typeof useFormulario>;

// Primeiro passo da Nota: a DANFE preenche remetente, destinatário, cidades, CEPs e carga.
function ComecePelaDanfe({ f, nota, agir }: { f: Formulario; nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  return (
    <Placa titulo="Comece pela DANFE">
      <Text style={e.texto}>A DANFE é o papel que vem com a carga. Com ela, o app preenche quase tudo; depois é só conferir.</Text>
      <Botao e={e} texto="Tirar foto da DANFE" acao={() => agir(async () => {
        const lida = await fotografarELer(nota?.name, { guardar: (p) => f.guardarLinhas(p, nota?.name) });
        if (lida) f.preencher(lida);
      })} secundario />
      <Botao e={e} texto="Enviar o PDF da DANFE" acao={() => agir(async () => {
        const lida = await escolherELerPdf(nota?.name);
        if (lida) f.preencher(lida);
      })} secundario />
      <LerCodigo texto="Ler o código de barras da DANFE" aberto={f.camera} alternar={() => f.setCamera(!f.camera)} nota={nota?.name} aoLer={(c) => f.preencher({ ...c, conferencia: c })} />
      {f.leitura ? <Faixa texto={f.leitura} /> : null}
      <NaoLidos f={f} nota={nota?.name} agir={agir} />
    </Placa>
  );
}

function NotasFiscaisECarga({ f }: { f: Formulario }) {
  const { e, escolha } = useEstilos();
  const { campos, mudar } = f;
  return (
    <Placa titulo="Notas fiscais e carga">
      {f.doFrete.length ? null : <Campo e={e} rotulo="Chaves das NF-e (uma por linha)" formato="chaves" valor={f.chaves} mudar={(v) => (f.setChaves(v), f.corrigido('nfes'))} erro={f.erros.nfes} linhas />}
      {(f.doFrete.length ? f.doFrete.every((x) => x.chaves.trim()) : f.chaves.trim()) ? null : (
        <Campo e={e} rotulo="Carga sem NF-e, como uma mudança: descrição da carga" valor={campos.declaracao} mudar={mudar('declaracao')} />
      )}
      <Linhas f={f} lista={f.doFrete.length ? CARGA.filter(([c]) => !NAS_ENTREGAS.includes(c)) : CARGA} />
      <Escolha e={escolha} rotulo="Tipo de carga" opcoes={(campos.tipo_carga ?? '05') in TIPO_CARGA ? TIPO_CARGA : { ...TIPO_CARGA, [campos.tipo_carga]: 'O da Carga do Frete' }} valor={campos.tipo_carga} mudar={mudar('tipo_carga')} />
      {f.subcontratado ? null : f.travados.includes('toma') ? (
        <Resumo e={e} rotulo="Quem paga o frete (tomador)" valor={{ ...TOMADOR, '4': 'Quem contratou o Frete' }[campos.toma ?? '0']} />
      ) : (
        <Escolha e={escolha} rotulo="Quem paga o frete (tomador)" opcoes={TOMADOR} valor={campos.toma} mudar={mudar('toma')} />
      )}
    </Placa>
  );
}

// Leva ao primeiro campo marcado, com o cursor nele. A tela de baixo da pilha também pode ter um: vale o visível.
// shortcut: só na web, como o scrollIntoView de app/nota.tsx; no aparelho o formulário abre no topo, com o erro marcado.
function irAoErro() {
  if (typeof document === 'undefined') return;
  const campo = [...document.querySelectorAll<HTMLElement>('[aria-invalid="true"]')].find((x) => x.offsetParent);
  campo?.scrollIntoView({ block: 'center' });
  campo?.focus({ preventScroll: true });
}

// As placas da edição. paraTac: a Empresa prepara a Nota e quem emite é o TAC, em /preparada (#88).
// conferirSecundario: quando outra placa da tela já tem o botão principal (o Emitir o MDF-e da Averbação).
export function EditarNota(props: { f: Formulario; nota?: Nota; frota: Frota; agir: Agir; paraTac: boolean; conferir: () => void; conferirSecundario?: boolean; irAoErro?: boolean }) {
  const { f, nota, frota, agir, paraTac } = props;
  const { e, escolha } = useEstilos();
  const { campos, mudar } = f;
  const varias = !!f.doFrete.length;
  const semSinal = useSemSinal();
  useEffect(() => {
    if (props.irAoErro) irAoErro();
  }, []);
  return (
    <>
      {paraTac ? <Placa titulo="TAC contratado"><Linhas f={f} lista={TAC} /></Placa> : null}
      {f.travados.length ? (
        <Text style={e.texto}>Esta Nota veio do Frete fechado. O valor, quem paga, a forma e o prazo do pagamento, o CIOT e o caminhão já estão certos e não mudam aqui. Confira o resto e complete as NF-e, o valor da carga e a averbação.</Text>
      ) : null}
      {paraTac || semSinal || varias ? null : <ComecePelaDanfe f={f} nota={nota} agir={agir} />}
      {!paraTac && !nota && frota.temFrota ? <Caminhao frota={frota} f={f} /> : null}
      <Placa titulo="Percurso">
        {varias ? null : <Linhas f={f} lista={PERCURSO} />}
        {campos.percurso || (campos.origem_uf && campos.destino_uf && campos.origem_uf.toUpperCase() !== campos.destino_uf.toUpperCase()) ? (
          <Campo e={e} rotulo="Estados no caminho, entre a origem e o destino (por exemplo MG, SP)" valor={campos.percurso} mudar={mudar('percurso')} erro={f.erros.percurso} />
        ) : null}
        {f.cidade ? <Faixa texto={f.cidade} /> : null}
      </Placa>
      {varias ? <EntregasDoFrete f={f} /> : (
        <>
          <CamposDaParte f={f} titulo="Remetente" parte="remetente" valor={f.remetente} setValor={f.setRemetente} />
          <CamposDaParte f={f} titulo="Destinatário" parte="destinatario" valor={f.destinatario} setValor={f.setDestinatario} />
        </>
      )}
      {campos.toma === '4' && !f.subcontratado ? <CamposDaParte f={f} titulo="Tomador" parte="tomador" valor={f.tomador} setValor={f.setTomador} /> : null}
      {nota?.ligada ? (f.subcontratado && <DoRepasse f={f} />) : <ContratadoPorTransportadora f={f} agir={agir} />}
      <NotasFiscaisECarga f={f} />
      {varias ? null : <OutrasEntregas f={f} nota={nota} agir={agir} />}
      <CiotEPagamento f={f} nota={nota} paraTac={paraTac} />
      <Placa titulo="Seguro da carga">
        <Escolha e={escolha} rotulo="Quem fez o seguro" opcoes={SEGURO} valor={campos.seguro_responsavel} mudar={mudar('seguro_responsavel')} />
        <Text style={e.texto}>{AVISO_SEGURO[campos.seguro_responsavel ?? '1']}</Text>
        <Linhas f={f} lista={APOLICE} />
        <Text style={e.apoio}>Se a seguradora só dá a averbação depois do CT-e, deixe em branco: sai o CT-e e o MDF-e sai quando o número entrar.</Text>
      </Placa>
      <Placa titulo="Vale-pedágio">
        <Text style={e.texto}>Opcional. Quem paga o vale-pedágio é quem contratou o frete (Lei 10.209/2001, art. 1º). O app só registra o que você recebeu.</Text>
        <Linhas f={f} lista={VALE_PEDAGIO} />
        {/* Os códigos 10 a 14 viram chave numérica e o objeto os põe antes do 02: a lista sai na ordem dos eixos. */}
        <View role="radiogroup" aria-label="Categoria do veículo" style={e.campo}>
          <Text style={e.rotulo}>Categoria do veículo</Text>
          {Object.entries(CATEGORIA).sort(([a], [b]) => a.localeCompare(b)).map(([codigo, nome]) => (
            <Opcao key={codigo} e={escolha} texto={nome} marcada={campos.vale_pedagio_categoria === codigo} aoEscolher={() => mudar('vale_pedagio_categoria')(codigo)} />
          ))}
        </View>
      </Placa>
      <Botao e={e} texto="Conferir" acao={props.conferir} secundario={props.conferirSecundario} />
    </>
  );
}
