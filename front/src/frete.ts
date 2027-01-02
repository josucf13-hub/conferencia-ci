// Tipos e formatos das telas de Carga do Frete (#93). A API é rota.frete.carga.
import { placa, real } from './formatos';
import type { DeTeste } from './de-teste';

export type Carga = {
  name: string;
  empresa_nome: string;
  teste?: DeTeste; // só nas Cargas da Empresa de teste
  modalidade: string;
  origem: string;
  destino: string;
  coleta_inicio: string;
  coleta_fim: string;
  tipo_carga: string;
  eixos: number;
  veiculo_exigido: string;
  produto: string;
  peso_kg: number;
  valor: number;
  valor_anuncio: string;
  distancia_km: number;
  distancia_de_teste?: boolean; // no Simulado sem servidor de rota a distância é inventada, e o piso sai dela
  piso: number;
  volta_contratada?: number; // a volta vazia que a ANTT manda pagar
  destino_da_volta?: string | null;
  km_da_volta?: number;
  piso_da_volta?: number;
  situacao: string;
  motivo_da_pausa?: string | null;
  aceita_dividir?: number; // o caminhão com a carga de outra Empresa (#117)
};
/** A Carga dividida (#117). `ocupado` é da Empresa; `outro`, só de quem leva. */
export type Dividida = {
  aberta: boolean; mais_uma: boolean; com_duas: boolean; gera_o_ciot: boolean;
  ocupado?: { inicio: string; fim: string }; outro?: { frete: string; viagem: string; rota: string; no_trajeto: boolean };
};
export type Dividir = { junto?: string | null; fretes: { frete: string; rota: string; valor: number; placas: string }[]; soma: number; piso: number | null; km: number | null; aviso: string | null };
export type Parada = {
  ordem: number;
  tipo: string;
  cep: string;
  municipio: string;
  uf: string;
  endereco: string;
  janela_inicio: string;
  janela_fim: string;
  tem_internet: number;
  // Só para a Empresa dona e para quem fechou o Frete (#94b).
  latitude?: number;
  longitude?: number;
};
/** O piso sai da distância: no site de teste sem servidor de rota, a tela diz que os dois não valem. */
export const DISTANCIA_DE_TESTE = 'Distância de teste: ela não é a da estrada, e o piso que sai dela também não.';

/** O que vai de uma coleta para uma entrega, pela ordem das Paradas, e a parte do frete (#115). */
export type LinhaDaDivisao = { coleta: number; entrega: number; peso_kg: number; distancia_km: number; valor: number; ajuste_motivo?: string | null };
export type Detalhe = Carga & {
  paradas: Parada[];
  ncm: string;
  seguro_proprio: number;
  seguro_apolice?: string | null;
  quem_paga: string;
  adiantamento: number;
  forma_de_pagamento: string;
  prazo_dias_uteis: number;
  divisao?: LinhaDaDivisao[]; // vazia com uma coleta e uma entrega (#115)
  caminhoes?: number; // cada um é um Frete, com o mesmo peso, valor e rota (#115)
  estadia?: { valor_tonelada_hora: number; carencia_horas: number; desconto_horas: number } | null; // #105
  tabela_do_piso?: { fonte: string; vigencia_inicio: string } | null;
  minha: boolean;
  candidatos_em?: string | null; // para a Empresa, com prioridade de Entidade (#118)
  prioridade_ate?: string | null; // para o membro: até quando ele vê antes dos outros (#118)
  retirada?: boolean; // pela plataforma, por denúncia (#98)
  devolucao?: boolean; // #111: leva de volta a carga recusada na entrega
  transbordo?: boolean; // #110: o restante da carga de outro caminhão, que parou na estrada
  repasse?: boolean; // de uma Transportadora a um TAC (#114)
  repasse_do_frete?: string | null; // só para ela: o Frete que ela repassa
  reputacao?: Reputacao; // da Empresa (#120)
};

export const TIPOS_DE_CARGA = ['Granel sólido', 'Granel líquido', 'Frigorificada ou Aquecida', 'Conteinerizada', 'Carga Geral', 'Neogranel', 'Carga Granel Pressurizada'];
// A Carga perigosa ainda não é atendida: a opção existe para o servidor explicar.
export const PERIGOSA = 'Perigosa (carga geral)';
export const PARCIAL = 'Parcialmente contratada'; // vários caminhões, e ainda falta algum (#115)
export const MODALIDADES = ['Candidatura', 'Aceite imediato', 'Convite'];
export const POR_PERIODO = 'Contrato por período'; // só para quem tem um contrato ativo (#116)
/** O que cada modalidade quer dizer para quem publica. */
export const O_QUE_E: Record<string, string> = {
  Candidatura: 'você escolhe entre os interessados.',
  'Aceite imediato': 'o primeiro que aceitar leva.',
  Convite: 'só quem você escolher recebe.',
  [POR_PERIODO]: 'o caminhão que você já reservou, com o preço combinado.',
};

/** O que o servidor responde a tudo com o Frete desligado no Desk (rota/frete/papel.py, DESLIGADO). */
export const FECHADO = 'O Frete ainda não está aberto.';
/** O valor do anúncio em duas partes: o dinheiro e o imposto ("mais IBS e CBS, se houver"). */
export const doAnuncio = (c: { valor_anuncio: string }) => {
  const [, valor, imposto = ''] = c.valor_anuncio.match(/^(.*?)(?:, (.*))?$/)!;
  return [valor, imposto.charAt(0).toUpperCase() + imposto.slice(1)];
};

export { real }; // um jeito só de dizer dinheiro nos dois produtos
/** Os veículos de um conjunto, "ABC1234, DEF1D23": cada placa no formato dela, como `formatos.placas` do servidor. */
export const asPlacas = (conjunto?: string | null) => (conjunto ?? '').split(', ').map(placa).join(', ');
// O servidor fala "aaaa-mm-dd hh:mm:ss"; a tela, "dd/mm/aaaa hh:mm".
export const quando = (texto: string) => {
  const [dia, hora] = texto.slice(0, 16).split(/[ T]/);
  return `${dia.split('-').reverse().join('/')} ${hora}`;
};
/** As horas são todas de Brasília: quem carrega ou entrega em outro fuso precisa saber. Vazio nos outros estados. */
export const avisoDoFuso = (ufs: string[]) => (ufs.some((uf) => ['AC', 'AM', 'MS', 'MT', 'RO', 'RR'].includes(uf)) ? 'As horas são as de Brasília, e não as do lugar.' : '');
export const dia = (texto: string) => quando(texto).slice(0, 10);
export const paraOServidor = (texto: string) => {
  const [dia, hora = ''] = texto.trim().split(/\s+/);
  return `${dia.split('/').reverse().join('-')} ${hora}`.trim();
};

// Contratação (#95). A API é rota.frete.contratacao.
// A Reputação (#120): de rota.frete.reputacao.de. `media` vem vazia até o mínimo de avaliações.
export type Reputacao = {
  lado: 'Contratante' | 'Contratado';
  minimo: number;
  avaliacoes: number;
  media: number | null;
  criterios: Record<string, number> | null;
  concluidos: number;
  cancelamentos: number;
};
export type Perfil = { nome: string; tipo: string; documento: string; rntrc?: string | null; seguro: boolean; reputacao?: Reputacao | null };
export type Previsto = { valor: number; ibs?: number | null; cbs?: number | null; total?: number | null };
/** O repasse a um TAC (#114), conforme quem olha: o Embarcador só recebe quem leva; o TAC, só que foi repassado. */
export type Repasse = { quem_leva?: string; placas?: string | null; carga?: string | null; pode?: boolean; da_transportadora?: boolean };
export type FreteFechado = Previsto & {
  parado?: Parado | null;
  repasse?: Repasse | null;
  mesma_pessoa?: number; // #122
  name: string;
  carga: string; // vazia no Frete externo (#107)
  piso: number;
  situacao: string;
  rota: string;
  lado: 'Contratante' | 'Contratado';
  coleta_inicio: string;
  coleta_fim: string;
  viagem?: string | null; // a situação da Viagem (#112)
  despesas_de?: string | null; // a Viagem do Frete cancelado depois de sair
  contratante_nome: string;
  teste?: DeTeste;
  contratado: Perfil;
  convite_vence_em?: string | null;
  motivo_do_cancelamento?: string | null;
  placas?: string | null;
  eixos: number;
  adiantamento: number;
  forma_de_pagamento?: string | null;
  prazo_dias_uteis: number;
  faltam: string[];
  a_encerrar: Ciot[];
  a_cancelar?: Ciot[]; // o Frete caiu antes da coleta (#108)
  cancelamento?: boolean;
  estadias_a_emitir?: EstadiaAEmitir[]; // só no lado de quem emite (#106)
};
export type EstadiaAEmitir = { tipo: 'Coleta' | 'Entrega' | 'Frete'; valor: number; emitir_ate: string; nota: string };
// CIOT e Vale-Pedágio (#97). A API é rota.frete.ciot; a do CIOT que o app gera (#113), rota.frete.ciot_gerado.
export type Ciot = {
  numero: string; documento: string; placas: string; gerado_por: string; fim_previsto: string;
  /** Só no gerado pelo app: o que já foi pedido à ANTT, o MDF-e que segura o encerramento e a última resposta dela. */
  referencia?: string | null; pendente?: string | null; mdfe_aberto?: boolean; motivo?: string | null;
};
/** O app gera o CIOT deste Frete, e ele ainda não saiu. `quem_emite`: os papéis de quem pode, se não é quem olha. */
export type CiotPeloApp = { gerando: boolean; posso: boolean; quem_emite: string[]; pede_destinatario: boolean; faltam: string[]; recusado?: string | null };
export type CiotEPedagio = {
  dividida?: Dividida | null; pedagio?: number; // #117
  situacao: string;
  lado: 'Contratante' | 'Contratado';
  placas: string;
  faltam: string[];
  quem_gera: 'Contratante' | 'Contratado';
  sou_eu: boolean;
  ciot?: Ciot | null;
  fim_sugerido: string | null;
  /** A troca do caminhão que não coube na agenda (#96): nada mudou no Frete. */
  agenda?: Agenda;
  documento?: string | null;
  a_encerrar: Ciot[];
  a_cancelar?: Ciot[];
  gerando?: boolean;
  parada?: boolean; // #110: a Viagem parou na estrada, e quem leva pode pôr outro caminhão dele
  troca?: 'Pedida' | 'Na Nota' | null; // e já pôs: faltam os documentos do novo
  repassado?: boolean; // #114: o CIOT e o Vale-Pedágio são os do Frete de quem leva
  app?: CiotPeloApp | null;
  valor: number;
  piso: number;
  piso_da_volta?: number;
  km_da_volta?: number;
  falta_para_o_piso: number;
  pode_desistir: boolean;
  externo?: boolean; // #107: quem registrou digita também o que é de quem contratou
  vale_pedagio: { tipo?: string | null; fornecedor?: string | null; comprovante?: string | null; valor: number };
  veiculos: { name: string; tipo: string; placa: string; eixos: number }[];
  veiculo: string;
  reboques: string[];
};
/** A capacidade do conjunto e o que custa cada hora parada depois das livres: a Empresa lê antes de fechar. */
export type Parado = { capacidade_kg: number; por_hora: number; carencia_horas: number };
export const quilometros = (km: number) => `${km.toLocaleString('pt-BR')} km`;
export const quilos = (kg: number) => `${kg.toLocaleString('pt-BR')} kg`;
export const toneladas = (kg: number) => `${(kg / 1000).toLocaleString('pt-BR')} t`;
export const horaParada = (p: Parado) => (p.capacidade_kg
  ? `Leva ${toneladas(p.capacidade_kg)}. Depois de ${p.carencia_horas} horas parado na coleta ou na entrega, cada hora custa ${real(p.por_hora)}.`
  : 'Falta a capacidade no cadastro do caminhão. Sem ela, o app não calcula a espera.');
/** No Convite e no Aceite imediato quem fecha é o Contratado, e a capacidade só se conhece nessa hora. */
export const antesDeFechar = (e: NonNullable<Detalhe['estadia']>, peso_kg: number) =>
  `Depois de ${e.carencia_horas} horas parado, cada hora custa ${real(e.valor_tonelada_hora)} por tonelada que o caminhão pode levar, mesmo com carga menor${peso_kg ? `: pelo menos ${real((peso_kg / 1000) * e.valor_tonelada_hora)} por hora, pelo peso da Carga` : ''}. Quando o Contratado aceitar, você recebe a capacidade e o valor da hora, e pode contestar a capacidade até o caminhão sair.`;
export type Candidato = Previsto & { parado: Parado | null; name: string; situacao: string; eixos: number; perfil: Perfil; piso: number; abaixo_do_piso: boolean; mesma_pessoa?: boolean };
/** O bloqueio da agenda (#96): `motivo` some quando uma pessoa da equipe libera. */
export type Agenda = { motivo: string | null; revisao: { situacao: 'Aberta' | 'Liberada' | 'Mantida'; resposta: string | null; decidir_ate: string } | null };
/** A Transportadora marcou quem ia fechar como empregado dela (#112). */
export type Empregado = { motivo: string; pode_pedir: boolean; revisao: Agenda['revisao'] };
export type Condicoes = Previsto & {
  tipo: 'Caminhoneiro' | 'Transportadora';
  impedimento?: string | null;
  pode_pedir_aviso: boolean;
  aviso_pedido: boolean;
  avisos: string[];
  mesma_pessoa?: string | null; // o aviso, se quem leva também está na Empresa (#122)
  agenda?: Agenda | null;
  empregado?: Empregado | null;
  veiculos: { name: string; tipo: string; placa: string; eixos: number }[];
  adiantamento: number;
  forma_de_pagamento: string;
  prazo_dias_uteis: number;
  candidatura?: { name: string; situacao: string; valor: number } | null;
  repasse?: { mdfe_de_quem_leva: boolean } | null;
  dividir?: Dividir | null; // #117
  abaixo_do_piso?: string | null; // com o conjunto escolhido
  muda_os_eixos?: boolean;
};
export const pagamento = (p: { adiantamento: number; forma_de_pagamento?: string | null; prazo_dias_uteis: number }) =>
  `${p.forma_de_pagamento}, ${p.prazo_dias_uteis ? `em até ${p.prazo_dias_uteis} dias úteis` : 'à vista'}. ${p.adiantamento ? `Adiantamento de ${real(p.adiantamento)}.` : 'Sem adiantamento.'}`;
export const total = (p: Previsto) =>
  p.total == null
    ? `${real(p.valor)}, mais IBS e CBS, se houver. O total com imposto não pôde ser calculado agora.`
    : p.ibs || p.cbs
      ? `${real(p.total)} (${real(p.valor)}, mais IBS de ${real(p.ibs ?? 0)} e CBS de ${real(p.cbs ?? 0)})`
      : `${real(p.total)}, sem IBS nem CBS por cima`;

// Contrato por período (#116). A API é rota.frete.periodo.
export type Contrato = {
  name: string; lado: 'Contratante' | 'Contratado'; situacao: 'Proposto' | 'Ativo' | 'Encerrado'; motivo?: string | null; ativo: boolean;
  contratante_nome: string; contratado: Perfil; inicio: string; fim: string; termina_em: string; aviso_dias: number; aviso_de?: string | null;
  veiculo_exigido: string; eixos_pedidos: number; placas?: string | null; eixos: number; troca_placas?: string | null; troca_eixos?: number | null;
  parado?: Parado | null; troca_parado?: Parado | null; // a capacidade e a hora parada do caminhão reservado e do pedido na troca
  preco_por: 'Km' | 'Rota'; valor_km: number; rotas: { municipio_origem: string; uf_origem: string; municipio_destino: string; uf_destino: string; valor: number }[];
  forma_de_pagamento: string; prazo_dias_uteis: number; adiantamento: number; termos: string[];
  fretes: { name: string; carga: string; situacao: string; valor: number; contratado_em: string }[];
};
export type Veiculo = { name: string; tipo: string; placa: string; eixos: number };
