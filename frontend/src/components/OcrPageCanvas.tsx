import { useEffect, useId, useLayoutEffect, useState } from 'react'
import { formatOcrError, ocrApi, type OcrCapability } from '../api'
import { projectOcrBox, validOcrTransform } from '../evidence'
import type { OcrBox, OcrPreview } from '../types'

export function OcrPageCanvas({ page, preview, capability, lines, active, onSelect, onImageReady, onError }: {
  page: number
  preview: OcrPreview | null
  capability: OcrCapability | null
  lines: { index: number; box: OcrBox | null }[]
  active: number | null
  onSelect: (index: number) => void
  onImageReady: (ready: boolean) => void
  onError: (error: unknown) => void
}) {
  const id = useId()
  const [url, setUrl] = useState<string | null>(null)
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [zoom, setZoom] = useState('fit')

  useLayoutEffect(() => { onImageReady(false) }, [attempt, capability, onImageReady, preview])

  useEffect(() => {
    if (!preview || !capability) return
    const request = new AbortController()
    let objectUrl: string | undefined
    void ocrApi.image(capability, page, request.signal).then((blob) => {
      if (request.signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      setUrl(objectUrl)
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) {
        setError(formatOcrError(failure, { page }))
        onError(failure)
      }
    })
    return () => {
      request.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [attempt, capability, onError, page, preview])

  const shown = Boolean(capability && url && !error)
  const valid = preview && shown && size && validOcrTransform(preview, size.width, size.height)
  const activeLine = lines.find((line) => line.index === active)
  const region = valid && activeLine ? projectOcrBox(activeLine.box, preview) : null
  const cropRatio = region && size ? region.width * size.width / (region.height * size.height) : 0

  return <section className="ocr-image-pane" aria-labelledby={id}>
    <div className="ocr-image-toolbar">
      <h4 id={id}>Ảnh gốc</h4>
      {shown && <label>Thu phóng <select value={zoom} onChange={(event) => setZoom(event.target.value)}>
        <option value="fit">Vừa khung</option>
        {[75, 100, 125, 150, 200].map((scale) => <option key={scale} value={scale}>{scale}%</option>)}
      </select></label>}
    </div>
    {!preview || !capability ? <p>Ảnh gốc của trang này hiện không khả dụng.</p>
      : error ? <div role="alert">
        <p>{error}</p>
        <button type="button" className="ocr-small-button" onClick={() => {
          setUrl(null)
          setSize(null)
          setError('')
          onImageReady(false)
          setAttempt(attempt + 1)
        }}>Thử tải lại ảnh</button>
      </div> : !url ? <p role="status">Đang tải ảnh gốc…</p> : null}
    {shown && url && preview && <div className="ocr-image-scroll">
      <div className="ocr-image-frame" style={zoom === 'fit' ? undefined : { width: `${Number(zoom) / 100 * (size?.width ?? preview.width_px)}px` }}>
        <img src={url} alt={`Ảnh gốc trang ${page}`} draggable={false}
          onLoad={(event) => {
            const { naturalWidth, naturalHeight } = event.currentTarget
            setSize({ width: naturalWidth, height: naturalHeight })
            onImageReady(naturalWidth > 0 && naturalHeight > 0)
          }}
          onError={() => { setError('Không đọc được ảnh gốc. Hãy thử tải lại.'); onImageReady(false) }} />
        {valid && lines.map(({ index, box }) => {
          const projected = projectOcrBox(box, preview)
          return projected && <button key={index} type="button" className="ocr-image-region"
            style={{ left: `${projected.left}%`, top: `${projected.top}%`, width: `${projected.width}%`, height: `${projected.height}%` }}
            aria-label={`Vị trí dòng ${index + 1} trên ảnh`} aria-pressed={index === active}
            onClick={() => onSelect(index)}><span aria-hidden="true">{index + 1}</span></button>
        })}
      </div>
    </div>}
    {shown && size && !valid && <p role="status">Tọa độ vùng chữ không khớp ảnh gốc. Đã tắt đánh dấu trên ảnh.</p>}
    {valid && activeLine && !region && <p role="status">Dòng đang chọn không có vùng ảnh một dòng đáng tin cậy.</p>}
    {region && cropRatio > 0 && <figure className="ocr-active-crop">
      <figcaption>Vùng ảnh gốc · Dòng {(active ?? 0) + 1}</figcaption>
      <div className="ocr-crop-window">
        <div role="img" aria-label={`Vùng ảnh gốc dòng ${(active ?? 0) + 1}`} style={{
          width: `min(100%, ${cropRatio * 84}px)`, aspectRatio: cropRatio,
          backgroundImage: `url("${url}")`,
          backgroundSize: `${10000 / region.width}% ${10000 / region.height}%`,
          backgroundPosition: `${region.width === 100 ? 0 : region.left / (100 - region.width) * 100}% ${region.height === 100 ? 0 : region.top / (100 - region.height) * 100}%`,
        }} />
      </div>
    </figure>}
  </section>
}
