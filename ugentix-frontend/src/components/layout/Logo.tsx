import { Link } from 'react-router-dom';
import logoMark from '../../assets/brand/logo-mark.png';
import './layout.css';

interface LogoProps {
  to?: string;
  /** Visual size of the logo. */
  size?: 'md' | 'lg';
}

/** UGENTIX logo: the supplied "U" mark followed by the "GENTIX" wordmark, so it reads UGENTIX. */
export function Logo({ to = '/', size = 'md' }: LogoProps) {
  return (
    <Link to={to} className={`logo logo--${size}`} dir="ltr" aria-label="UGENTIX home">
      <img src={logoMark} alt="" className="logo__mark" />
      <span className="logo__word" aria-hidden="true">GENTIX</span>
    </Link>
  );
}
