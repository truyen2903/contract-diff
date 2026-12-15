import { ArrowRight, FileSearch, GitCompareArrows, HardDrive, ListTree, MoveRight, Scale, ShieldCheck } from 'lucide-react'
import './HomePage.css'

const FEATURES = [
  {
    icon: ListTree,
    title: 'Ghép theo cấu trúc Điều – Khoản',
    text: 'Tách hợp đồng thành cây Điều – Khoản rồi ghép theo nội dung, không theo số hiệu hay vị trí dòng.',
  },
  {
    icon: GitCompareArrows,
    title: 'Phân biệt di chuyển và đánh số lại',
    text: 'Điều khoản đổi chỗ được nhận ra là di chuyển, các Điều chỉ bị đánh số lại không bị báo là thay đổi.',
  },
  {
    icon: Scale,
    title: 'Làm nổi bật giá trị định lượng',
    text: 'Số tiền, tỷ lệ, ngày, thời hạn được chuẩn hóa rồi so sánh và gắn mức ưu tiên kèm trang nguồn.',
  },
] as const

const STEPS = [
  ['Đọc tệp', 'Văn bản hoặc PDF, lấy dòng chữ kèm tọa độ'],
  ['Chuẩn hóa', 'Unicode NFC, ẩn đầu và chân trang lặp'],
  ['Dựng cây', 'Nhận dạng Điều, Khoản, khối chữ ký'],
  ['Ghép nút', 'TF-IDF, Hungarian, Weighted LIS'],
  ['So sánh', 'Từ ngữ, bảng biểu, đoạn chuyển'],
  ['Ưu tiên', 'Bốn mức từ Thấp đến Nghiêm trọng'],
] as const

export function HomePage({ onStart }: { onStart: () => void }) {
  return (
    <div className="home">
      <section className="home-hero" aria-labelledby="home-title">
        <div className="home-hero-text">
          <p className="home-kicker">So sánh phiên bản hợp đồng tiếng Việt</p>
          <h1 id="home-title">Thấy ngay điều khoản nào đã đổi, đổi gì và có quan trọng không</h1>
          <p className="home-lead">
            ContractDiff so sánh hai phiên bản hợp đồng theo cấu trúc Điều – Khoản thay vì theo từng dòng chữ,
            và chạy ngay trên máy của bạn.
          </p>
          <div className="home-actions">
            <button type="button" className="button button-primary home-cta" onClick={onStart}>
              Bắt đầu so sánh <ArrowRight size={18} aria-hidden="true" />
            </button>
            <a className="button button-secondary" href="#home-steps">Xem cách hoạt động</a>
          </div>
          <ul className="home-facts" aria-label="Đầu vào hỗ trợ">
            <li><FileSearch size={16} aria-hidden="true" /> Văn bản thuần và PDF (kể cả bản scan)</li>
            <li><HardDrive size={16} aria-hidden="true" /> Không lưu hợp đồng trên máy chủ</li>
          </ul>
        </div>

        <div className="home-preview" aria-label="Ví dụ kết quả so sánh">
          <div className="home-preview-head">
            <span>Kết quả phân tích</span>
            <span className="home-preview-count">3 thay đổi</span>
          </div>
          <div className="home-row home-row-moved">
            <div className="home-row-title">
              <span>Điều 5 <MoveRight size={14} aria-hidden="true" /> Điều 3</span>
              <strong>Phạt vi phạm</strong>
            </div>
            <div className="home-row-tags">
              <span className="home-tag tag-moved">Di chuyển + sửa</span>
              <span className="home-tag tag-critical">Nghiêm trọng</span>
            </div>
            <p className="home-row-diff">Bên vi phạm chịu phạt <del>5%</del> <ins>8%</ins> giá trị phần nghĩa vụ bị vi phạm.</p>
          </div>
          <div className="home-row">
            <div className="home-row-title">
              <span>Điều 2</span>
              <strong>Giá trị hợp đồng</strong>
            </div>
            <div className="home-row-tags"><span className="home-tag tag-critical">Nghiêm trọng</span></div>
            <p className="home-row-diff"><del>12.000.000</del> <ins>15.000.000</ins> đồng · trang 1</p>
          </div>
          <div className="home-row">
            <div className="home-row-title">
              <span>Điều 3 <MoveRight size={14} aria-hidden="true" /> Điều 4</span>
              <strong>Thanh toán</strong>
            </div>
            <div className="home-row-tags"><span className="home-tag tag-renumbered">Chỉ đánh số lại</span></div>
          </div>
        </div>
      </section>

      <section className="home-section" aria-labelledby="home-features">
        <h2 id="home-features">Khác gì so với so sánh theo dòng?</h2>
        <div className="home-features">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <article key={title} className="home-feature">
              <span className="home-feature-icon" aria-hidden="true"><Icon size={20} /></span>
              <h3>{title}</h3>
              <p>{text}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="home-section" id="home-steps" aria-labelledby="home-steps-title">
        <h2 id="home-steps-title">Sáu bước xử lý</h2>
        <ol className="home-steps">
          {STEPS.map(([title, text], i) => (
            <li key={title}>
              <span className="home-step-num">{String(i + 1).padStart(2, '0')}</span>
              <strong>{title}</strong>
              <span>{text}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="home-band" aria-label="Bắt đầu">
        <div>
          <h2>Sẵn sàng so sánh hai phiên bản?</h2>
          <p>Chọn hai tệp văn bản hoặc PDF, kết quả hiện trong vài giây.</p>
        </div>
        <button type="button" className="button home-band-cta" onClick={onStart}>
          Bắt đầu so sánh <ArrowRight size={18} aria-hidden="true" />
        </button>
      </section>

      <footer className="home-footer">
        <p><ShieldCheck size={14} aria-hidden="true" /> Mức ưu tiên là gợi ý kỹ thuật theo quy tắc, không phải tư vấn pháp lý.</p>
        <p>Đồ án tốt nghiệp · Nguyễn Trọng Truyền · Trường Đại học Vinh</p>
      </footer>
    </div>
  )
}
