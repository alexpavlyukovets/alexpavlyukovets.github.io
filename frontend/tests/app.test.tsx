import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../src/App';

describe('portfolio app', () => {
  it('renders the main portfolio sections and real repository links', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: /alex/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /selected projects/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open mysql solutions repository/i })).toHaveAttribute('href', 'https://github.com/alexpavlyukovets/MySQL-Solutions');
    expect(screen.getByRole('heading', { name: /static delivery, implemented as a cloud-native stack/i })).toBeInTheDocument();
    expect(screen.getByText(/43 Terraform-managed resources/i)).toBeInTheDocument();
  });

  it('presents the live AWS portfolio project with verified repository and release links', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: /aws cloud & devops portfolio/i })).toBeInTheDocument();
    expect(screen.getByText('Live / Production')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open aws cloud & devops portfolio repository/i })).toHaveAttribute('href', 'https://github.com/alexpavlyukovets/alexpavlyukovets.github.io');
    expect(screen.getByRole('link', { name: /release history/i })).toHaveAttribute('href', 'https://github.com/alexpavlyukovets/alexpavlyukovets.github.io/releases');
  });

  it('describes the serverless origin analytics architecture and its reporting boundary', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: /event-driven s3 origin analytics/i })).toBeInTheDocument();
    expect(screen.getAllByText(/python 3.13 lambda/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/not total website requests or unique visitors/i)).toBeInTheDocument();
    expect(screen.getByText(/16\/16 python unit tests/i)).toBeInTheDocument();
  });

  it('uses a dimensioned, descriptive profile image to prevent layout shift', () => {
    render(<App />);
    const image = screen.getByRole('img', { name: /alex pavlyukovets holding a glass lens/i });
    expect(image).toHaveAttribute('src', '/images/alex-pavlyukovets.webp');
    expect(image).toHaveAttribute('width', '640');
    expect(image).toHaveAttribute('height', '640');
    expect(image).toHaveAttribute('loading', 'lazy');
  });

  it('opens and closes the mobile navigation accessibly', async () => {
    const user = userEvent.setup();
    render(<App />);
    const button = screen.getByRole('button', { name: /open navigation menu/i });
    await user.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    await user.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });
});
