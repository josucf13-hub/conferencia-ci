// A foto do documento do caminhão (CRLV-e), pelo mesmo caminho da foto da DANFE. O servidor apaga o arquivo depois de ler.
import { esperarLeitura, prepararFoto, subirFoto } from './danfe';

export type Caminhao = Partial<Record<'placa' | 'uf' | 'tipo' | 'tp_rod' | 'tp_car' | 'eixos', string | number | null>>;

export async function lerCaminhao(original: File): Promise<{ veiculo: Caminhao; aviso?: string }> {
  const foto = await subirFoto(original.type === 'application/pdf' ? original : (await prepararFoto(original)).foto);
  if (!foto) throw new Error('A foto não subiu. Tente de novo ou preencha à mão.');
  return esperarLeitura('rota.emissor.crlv', { foto });
}
