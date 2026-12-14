# Clip Compila

Ferramenta para transformar clipes curtos em um vídeo horizontal e extrair miniaturas no computador. Voltada a quem precisa reaproveitar vídeos verticais, montar compilações e respeitar um limite de tamanho.

## Requisitos

- Python 3.10 ou posterior.
- FFmpeg com os executáveis `ffmpeg` e `ffprobe` no `PATH`, suporte a `reset_sar` no filtro `scale` e codificadores `libx264`, `aac` e `mjpeg`. Testado no Windows com FFmpeg 8.1.2.
- Pasta de saída em um disco que aceite hard links, como NTFS. A gravação usa esse recurso para impedir que um resultado substitua um arquivo existente.

## Uso

```sh
python clip_compila.py compilar compilacao.mp4 "clipe 1.mp4" clipe-2.webm --max-mb 95
python clip_compila.py miniatura compilacao.mp4 --second 3 -o capa.jpg
```

`compilar` aceita MP4, MOV, MKV e WebM locais. Mantém a ordem dos clipes, usa a primeira faixa de áudio e insere silêncio onde não há áudio. Preenche as bordas com uma versão desfocada quando necessário. Exporta MP4 com H.264 e AAC a 30 quadros por segundo. A altura padrão é 1080 pixels. Para reduzir o processamento, use `--height 720`.

`--max-mb` usa megabytes decimais. Se o primeiro resultado ultrapassar o limite, a ferramenta tenta recomprimir o vídeo. Se mesmo assim o resultado ficar grande demais, informa o erro e preserva o destino. Limites muito baixos para a duração podem impedir a exportação. O processamento usa espaço temporário no disco de destino.

`miniatura` gera JPEG de 1280 × 720 com recorte central. Sem `--second`, captura um quadro a 37% da duração. A saída padrão tem o nome do clipe e a extensão `.jpg`.

Os clipes ficam no computador. O código chama o FFmpeg instalado como programa separado e o projeto não distribui seus binários.

## Teste de integração

Execute `python -m unittest -v` com o FFmpeg no `PATH`. O teste gera os clipes de exemplo em uma pasta temporária e também usa o codificador `libvpx-vp9` para criar um dos clipes sintéticos.

## Licença

O código deste projeto está sob a licença [MIT](LICENSE).

